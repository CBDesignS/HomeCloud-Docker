# Third-party software

HomeCloud's MIT licence covers its own source. Dependencies retain their own licences. This project builds locally from python:3.12-slim. The base image, Python, OpenSSL and operating system packages have separate terms. Review /usr/share/doc/*/copyright and the Python distribution licence when redistributing a built image.

| Runtime package | Licence |
| --- | --- |
| Flask, Werkzeug, Jinja2, MarkupSafe, itsdangerous, Click, Blinker | BSD-3-Clause |
| Gunicorn | MIT |
| Zeroconf | LGPL-2.1-or-later, [source](https://github.com/python-zeroconf/python-zeroconf) |
| Segno | BSD-3-Clause |
| Pillow | MIT-CMU |
| Packaging | Apache-2.0 or BSD-2-Clause |
| pip installer | MIT, with separately licensed vendored dependencies |

See [requirements.txt](requirements.txt) for direct pins. Installed package metadata and licence files are under the Python site-packages directory in each distribution's .dist-info folder. Preserve these files when redistributing. Transitive versions may change between builds. Inspect the exact image with `docker compose exec homecloud python -m pip list`. Test dependencies in requirements-test.txt are separate from runtime packages.
