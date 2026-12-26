# Third-party notices

LTH Overlays includes or is built with the software and files below. Each keeps its own licence. In the Windows
package, `python/` holds Python and the libraries, `app/` holds the app and its data files.

## Software in the Windows package

| Part | Version | Licence | Where the licence text is |
| --- | --- | --- | --- |
| [Python](https://www.python.org/) (portable build by [python-build-standalone](https://github.com/astral-sh/python-build-standalone)) | 3.13.18 | PSF License 2.0; bundled libraries have their own licences | `python/LICENSE.txt` |
| [Qt](https://www.qt.io/) 6 and [PySide6 / Shiboken6](https://pyside.org/) | 6.12.0 | LGPL v3 (used under this option; also offered as GPL v2 / v3 or commercial) | https://www.gnu.org/licenses/lgpl-3.0.html |
| [Qt WebEngine](https://doc.qt.io/qt-6/qtwebengine-index.html), based on [Chromium](https://www.chromium.org/) (Studio and the preview in Stream Control) | 6.12.0 | LGPL v3; Chromium and its parts: BSD-3-Clause and other licences | https://doc.qt.io/qt-6/qtwebengine-licensing.html |
| [NumPy](https://numpy.org/) | 2.5.5 | BSD-3-Clause and others for bundled parts | `python/Lib/site-packages/numpy-2.5.5.dist-info/licenses/` |
| [PyYAML](https://pyyaml.org/) | 6.0.5 | MIT | `python/Lib/site-packages/pyyaml-6.0.5.dist-info/licenses/` |
| [pip](https://pip.pypa.io/) (comes with the Python build, not used by the app) | 26.2.2 | MIT | `python/Lib/site-packages/pip-26.2.2.dist-info/licenses/` |

Qt and PySide6 are not modified. They are separate `.dll` and `.pyd` files in
`python/Lib/site-packages/PySide6` and `shiboken6`, so you can replace them with your own build of the same version.
Source code: https://download.qt.io/official_releases/qt/ and https://code.qt.io/cgit/pyside/pyside-setup.git/

## Code and data in the app

- **three.js** (in `lth_overlays/data/stream/lth3d.js`), MIT, Copyright 2010-2024 Three.js Authors,
  https://github.com/mrdoob/three.js
- **f1-circuits** (track outlines in `lth_overlays/data/tracks` and `lth_overlays/data/stream/tracks`, resampled),
  MIT, Copyright (c) 2019-2025 Tomislav Bacinger, https://github.com/bacinger/f1-circuits
- **irDashies** (iRacing flair to country table in `lth_timing/countries.py`), MIT,
  Copyright (c) 2024 Tarik Alani, https://github.com/tariknz/irdashies
- **country-flags** (`lth_overlays/data/flags`), public domain, by Hampus Nilsson and contributors, from Wikimedia
  Commons, https://github.com/hampusborgos/country-flags
- **Lucide** (the shape of the wrench icon in `lth_overlays/control/style.py`), ISC, https://lucide.dev
- **car-logos-dataset** (most of `lth_overlays/data/logos`, edited by `tools/build_logos.py`), MIT for the
  collection, https://github.com/filippofilip95/car-logos-dataset

### MIT License (three.js, f1-circuits, irDashies, car-logos-dataset)

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Fonts

All fonts are under the SIL Open Font License 1.1. The full texts are next to the fonts: `lth_overlays/data/fonts/OFL-*.txt`
and `lth_overlays/data/ui/OFL-inter.txt`.

- Copyright 2020 The Inter Project Authors (https://github.com/rsms/inter) (`OFL-inter.txt`)
- Copyright 2019 The Archivo Narrow Project Authors (https://github.com/Omnibus-Type/ArchivoNarrow) (`OFL-archivonarrow.txt`)
- Copyright 2017 The Barlow Project Authors (https://github.com/jpt/barlow) (`OFL-barlow.txt`)
- Copyright 2017 The Barlow Project Authors (https://github.com/jpt/barlow) (`OFL-barlowcondensed.txt`)
- Copyright 2017 The Barlow Project Authors (https://github.com/jpt/barlow) (`OFL-barlowsemicondensed.txt`)
- Copyright 2018 The Chakra Petch Project Authors (https://github.com/m4rc1e/Chakra-Petch.git) (`OFL-chakrapetch.txt`)
- Copyright 2019 The Chivo Project Authors (https://github.com/Omnibus-Type/Chivo) (`OFL-chivo.txt`)
- Copyright 2012 The Encode Project Authors (impallari@gmail.com), with Reserved Font Name "Encode Sans”. (`OFL-encodesanssemicondensed.txt`)
- Copyright 2013 The Exo 2 Project Authors (https://github.com/googlefonts/Exo-2.0) (`OFL-exo2.txt`)
- Copyright 2022 The Figtree Project Authors (https://github.com/erikdkennedy/figtree) (`OFL-figtree.txt`)
- Copyright 2024 The Geist Project Authors (https://github.com/vercel/geist-font.git) (`OFL-geist.txt`)
- Copyright © 2017 IBM Corp. with Reserved Font Name "Plex" (`OFL-ibmplexsanscondensed.txt`)
- Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono) (`OFL-jetbrainsmono.txt`)
- Copyright 2020 The Kanit Project Authors (https://github.com/cadsondemak/kanit) (`OFL-kanit.txt`)
- Copyright 2018 The Manrope Project Authors (https://github.com/googlefonts/manrope) (`OFL-manrope.txt`)
- Copyright 2011 The Montserrat Project Authors (https://github.com/JulietaUla/Montserrat) (`OFL-montserrat.txt`)
- Copyright 2016 The Oswald Project Authors (https://github.com/googlefonts/OswaldFont) (`OFL-oswald.txt`)
- Copyright 2021 The Outfit Project Authors (https://github.com/Outfitio/Outfit-Fonts) (`OFL-outfit.txt`)
- Copyright 2019 The Oxanium Project Authors (https://github.com/sevmeyer/oxanium) (`OFL-oxanium.txt`)
- Copyright 2020 The Plus Jakarta Sans Project Authors (https://github.com/tokotype/PlusJakartaSans) (`OFL-plusjakartasans.txt`)
- Copyright (c) 2014, Indian Type Foundry (info@indiantypefoundry.com). (`OFL-rajdhani.txt`)
- Copyright 2024 The Red Hat Project Authors (https://github.com/RedHatOfficial/RedHatFont) (`OFL-redhatdisplay.txt`)
- Copyright 2011 The Roboto Project Authors (https://github.com/googlefonts/roboto-classic) (`OFL-robotocondensed.txt`)
- Copyright 2015 The Rubik Project Authors (https://github.com/googlefonts/rubik) (`OFL-rubik.txt`)
- Copyright (c) 2011-2012, Jovanny Lemonad (jovanny.ru), with Reserved Font Name "Russo" (`OFL-russoone.txt`)
- Copyright 2020 The Saira Project Authors (https://github.com/Omnibus-Type/Saira) (`OFL-saira.txt`)
- Copyright 2016 The Saira Project Authors (omnibus.type@gmail.com), with reserved font name "Saira". (`OFL-sairacondensed.txt`)
- Copyright 2016 The Saira Project Authors (omnibus.type@gmail.com), with reserved font name "Saira". (`OFL-sairasemicondensed.txt`)
- Copyright 2019 The Sofia Sans Project Authors (https://github.com/lettersoup/Sofia-Sans) (`OFL-sofiasanscondensed.txt`)
- Copyright 2019 The Sofia Sans Project Authors (https://github.com/lettersoup/Sofia-Sans) (`OFL-sofiasanssemicondensed.txt`)
- Copyright 2019 The Sora Project Authors (https://github.com/sora-xor/sora-font) (`OFL-sora.txt`)
- Copyright 2020 The Space Grotesk Project Authors (https://github.com/floriankarsten/space-grotesk) (`OFL-spacegrotesk.txt`)
- Copyright 2023 The Teko Project Authors (https://www.github.com/googlefonts/teko) (`OFL-teko.txt`)
- Copyright (c) 2009-2011 by Accademia di Belle Arti di Urbino and students of MA course of Visual design. Some rights reserved. (`OFL-titilliumweb.txt`)

## Logos, marks and product pictures

Car brand logos, pictures of steering wheels (`lth_overlays/data/wheels`) and product names are only used to show which
car or wheel you drive. Logos and marks belong to their owners. LTH Overlays is not affiliated with or endorsed by them,
nor by iRacing.com Motorsport Simulations.
