#!/usr/bin/env python3
"""Make a hosted build fit on GitHub, which refuses files over 100 MB: store each oversized WebAssembly file gzipped
and have the page unpack it as the app asks for it. Usage: shrink.py <version folder>. Does nothing if every file fits.
Env: SHRINK_OVER_MB (default 95): files larger than this are packed."""
import gzip
import hashlib
import json
import os
import re
import sys

LIMIT = int(os.environ.get("SHRINK_OVER_MB", "95")) * 1048576

LOADER = """// A program file here is stored gzipped, because GitHub refuses files over 100 MB. It is unpacked as it is asked for.
;(() => {
  const packed = new Set(%s.map((name) => new URL(name, globalThis.location.href).pathname));
  const real = globalThis.fetch;
  globalThis.fetch = (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input, globalThis.location.href);
    if (url.origin !== globalThis.location.origin || !packed.has(url.pathname)) return real.call(globalThis, input, init);
    return real.call(globalThis, url.pathname + '.gz', init).then((r) => (r.ok
      ? new Response(r.body.pipeThrough(new DecompressionStream('gzip')), { headers: { 'Content-Type': 'application/wasm' } })
      : r));
  };
})();
"""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def main(folder):
    files = [os.path.relpath(os.path.join(d, f), folder).replace(os.sep, "/") for d, _, fs in os.walk(folder) for f in fs]
    big = [n for n in files if os.path.getsize(os.path.join(folder, n)) > LIMIT]
    if not big:
        return
    other = [n for n in big if not n.endswith(".wasm")]
    if other:
        sys.exit(f"too large, and not a file the page can unpack: {', '.join(other)}")

    packed = {}
    for name in big:
        path = os.path.join(folder, name)
        with open(path, "rb") as f:
            data = f.read()
        small = gzip.compress(data, 9, mtime=0)
        if len(small) > LIMIT:
            sys.exit(f"{name}: still too large when compressed ({len(small) / 1048576:.0f} MB)")
        with open(path + ".gz", "wb") as f:
            f.write(small)
        os.remove(path)
        packed[name] = small
        print(f"packed {name}: {len(data) / 1048576:.1f} MB -> {len(small) / 1048576:.1f} MB")

    # Pages that name a packed file get the unpacking step first, and lose their preload of the file that is gone.
    pages, reached = [], set()
    for page in (n for n in files if n.endswith(".html")):
        text = read(os.path.join(folder, page))
        here = [n for n in packed if os.path.basename(n) in text]
        if not here:
            continue
        for name in here:
            text = re.sub(r'<link\b(?=[^>]*\brel="preload")[^>]*%s"[^>]*>' % re.escape(os.path.basename(name)), "", text)
        names = [os.path.relpath(n, os.path.dirname(page) or ".").replace(os.sep, "/") for n in here]
        loader = "<script>\n" + LOADER % json.dumps(names) + "</script>"
        head = re.search(r"<head\b[^>]*>", text)
        at = head.end() if head else 0
        write(os.path.join(folder, page), text[:at] + loader + text[at:])
        pages.append(page)
        reached.update(here)

    # A background worker doesn't share the page's step. A worker script beside a packed file that names it (or checks
    # for such a name) gets its own.
    workers = []
    for script in (n for n in files if n.endswith(".js") and "worker" in os.path.basename(n).lower()):
        text = read(os.path.join(folder, script))
        here = [n for n in packed if os.path.dirname(n) == os.path.dirname(script)
                and (os.path.basename(n) in text or "_bg\\.wasm" in text)]
        if not here:
            continue
        for page in (n for n in files if n.endswith(".html")):
            tag = r"<(?:link|script)\b(?=[^>]*\bintegrity=)[^>]*%s" % re.escape(os.path.basename(script))
            if re.search(tag, read(os.path.join(folder, page))):
                sys.exit(f"{script}: the page pins its contents, so it can't be given the unpacking step")
        write(os.path.join(folder, script), LOADER % json.dumps([os.path.basename(n) for n in here]) + text)
        workers.append(script)
        reached.update(here)
    if set(packed) - reached:
        sys.exit(f"nothing would unpack: {', '.join(sorted(set(packed) - reached))}")
    # Builds that carry a note of where they came from also say what was changed.
    note = os.path.join(folder, "SOURCE.txt")
    if os.path.exists(note):
        with open(note, "a", encoding="utf-8", newline="") as f:
            f.write("Changed for hosting: GitHub refuses files over 100 MB, so the program file is stored compressed "
                    "(.wasm.gz) and a script added to index.html unpacks it.\n")

    # An offline worker keeps a list of files to save, with their fingerprints (Solidcraft, and its build.json) or by
    # name only (EffectCraft). It has to be told what changed: it gives up if a listed file is missing.
    for listing in ("sw.js", "build.json"):
        path = os.path.join(folder, listing)
        if not os.path.exists(path):
            continue
        text = read(path)
        changes = {name: (name + ".gz", sha256(data)) for name, data in packed.items()}
        for changed in pages + workers:
            with open(os.path.join(folder, changed), "rb") as f:
                changes[changed] = (changed, sha256(f.read()))
        for old, (new, digest) in changes.items():
            text = re.sub(r'("file":\s*")%s("\s*,\s*"sha256":\s*")[0-9a-f]{64}"' % re.escape(old),
                          lambda m: f'{m[1]}{new}{m[2]}{digest}"', text)
        if any(re.search(r'"file":\s*"%s"' % re.escape(n), text) for n in packed):
            sys.exit(f"{listing} still lists a file that was packed")
        by_name = 0
        if listing == "sw.js":
            for name in packed:
                text, found = re.subn(r"""(["'])((?:\./)?%s)\1""" % re.escape(name), r"\1\2.gz\1", text)
                by_name += found
        # The offline worker lets a background worker's files through by name; the packed name has to pass too.
        text = text.replace(r"_bg\.wasm)$/", r"_bg\.wasm(?:\.gz)?)$/")
        # A new build number, so a browser that kept files under the old one fetches these.
        if listing == "build.json":
            number = r'("version":\s*")([^"]+)(")'
        elif by_name:
            number = r'(\bVERSION = ")([^"]+)(")'
        else:
            number = r'(\bVERSION = ")([^"]+)(", FILES)'
        text = re.sub(number, lambda m: f"{m[1]}{m[2]}-packed{m[3]}", text, count=1)
        write(path, text)


if __name__ == "__main__":
    main(sys.argv[1])
