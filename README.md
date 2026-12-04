# vectorcraft (Vibeclones mirror)

Hosted copies of the browser (WebAssembly) builds of [vectorcraft](https://github.com/storytold/vectorcraft), a Illustrator-style vector tool by ArtCraft. This repo only mirrors upstream release zips; the code is theirs.

- Latest: `/vectorcraft/latest/`
- Specific version: `/vectorcraft/v<version>/`
- Version list: `/vectorcraft/versions.json`

Each version folder is the unmodified contents of upstream's `vectorcraft-web-<version>.zip` release asset, including its license files. One exception: GitHub refuses files over 100 MB, so where a program file is larger than that, `scripts/shrink.py` stores it compressed (`.wasm.gz`) and adds a short script to `index.html` that unpacks it as the app loads. Upstream license: Apache-2.0. A scheduled workflow mirrors new releases.
