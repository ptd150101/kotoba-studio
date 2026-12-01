# Kotoba Studio frontend

Use Astryx (@astryxdesign/core) as the default design system for all new and revised UI. Use its components for dialogs, buttons, selectors, progress indicators, and feedback whenever available. Follow the existing theme tokens, light and dark modes, and Vietnamese, English, and Japanese translations.

Before implementing a new interface, check Astryx component APIs and use the project's installed version. Keep layouts stable when translations wrap and when installation progress changes. When a primitive is unavailable or breaks a required behavior, document the reason in the code and use an accessible alternative.

Verify UI changes with `npm run build` in `frontend` and Playwright browser tests covering the affected states.

## Coding and response skills

For every Kotoba Studio task, read and apply `.agents/skills/ponytail/SKILL.md` and `.agents/skills/i-have-adhd/SKILL.md`. The user's request to use both is already granted. Keep responses direct and easy to scan; complete the requested work with the smallest correct change. User instructions and higher-priority instructions take precedence when they conflict.

For UI changes, run the relevant Playwright browser tests and Chrome DevTools MCP when available; report any check that could not run. Check the installed component APIs before using Astryx, or shadcn where needed. For dependency changes, check documentation for the installed version via Context7 when available.
