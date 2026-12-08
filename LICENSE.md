# TokenCrunch — third-party notices

This app bundles the following open-source components. It works fully offline and has no network permission.

## Headroom (headroom-ai 0.45.0) — Apache License 2.0

Copyright the Headroom contributors.
Licensed under the Apache License, Version 2.0 (the "License"); you may not use this component except in compliance with the License. You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

## Toonify (toonify 1.6.0, the `toon` package) — MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## tiktoken 0.14.0 — MIT License

Copyright (c) 2022 OpenAI.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

The cl100k_base rank table bundled with this app is the data file published with tiktoken.

## CPython 3.13 (python-build-standalone) — PSF License Agreement

Copyright (c) 2001-2026 Python Software Foundation. All rights reserved. CPython is distributed under the Python Software Foundation License (version 2); the full text ships with CPython distributions.

## glibc 2.43 (Debian) — GNU Lesser General Public License v2.1+

The GNU C Library is free software under the terms of the GNU Lesser General Public License as published by the Free Software Foundation; either version 2.1 of the License, or (at your option) any later version. The library is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY. The bundled copies carry a small documented compatibility patch (see the project's BUILD-LOG.md): two syscalls Android's app sandbox forbids (set_robust_list, rseq) are made to report ENOSYS, as on older kernels; no other behavior is changed. Corresponding source: the Debian glibc 2.43 source package.

## Other bundled Python packages

Other bundled Python packages (anyio, httpx, httpcore, h11, click, rich, Pygments, markdown-it-py, mdurl, regex, certifi, idna, sniffio, opentelemetry-api, typing_extensions) ship under their respective BSD/MIT/Apache-2.0 licenses; their license files are included in the engine payload's dist-info metadata.
