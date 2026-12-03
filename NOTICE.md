# Attribution

Code, documentation and the original artwork drawn in code (the level and badge
pictures in `web/profile.js`) are covered by the MIT license in LICENSE.
Copyright (c) 2026 Cyera Research. The items below are not covered by it.

## Product names and logos

Harness and model names identify the products whose records are supported.
Their inclusion does not imply endorsement or affiliation.

The third-party product logos in `web/logos.js` (for example Claude, Codex,
Cursor, GitHub, Slack and Notion) belong to their owners and are excluded from
the MIT license. They are used only to identify those products.

## Cyera logo

The Cyera logo in `assets/cyera-logo.svg` belongs to Cyera and is excluded from
the MIT license. Its inclusion does not license Cyera's trademarks.

## Persona photos

The persona photos in `assets/personas/*.webp` are published by Cyera for use
in Agent Rewind. They are excluded from the MIT license and may not be reused
outside this project.

## Fonts

This repository does not contain any fonts. Cyera's licensed Haffer typeface is
used only when its file is placed in the git-ignored `assets/brand-fonts/`
folder. A local build then embeds it in the generated HTML, so that HTML
contains licensed font data and must not be shared. Build with `--no-fonts` for
anything you share; that HTML embeds no font and uses system sans-serif fonts.
Without the font file, every build falls back the same way.

## Private data

Private captures and histories are excluded from the repository and are not
part of its license.
