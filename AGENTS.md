# Kotoba Studio frontend

Use Astryx (@astryxdesign/core) as the default design system for all new and revised UI. Use its components for dialogs, buttons, selectors, progress indicators, and feedback whenever available. Follow the existing theme tokens, light and dark modes, and Vietnamese, English, and Japanese translations.

Before implementing a new interface, check Astryx component APIs and use the project's installed version. Keep layouts stable when translations wrap and when installation progress changes. When a primitive is unavailable or breaks a required behavior, document the reason in the code and use an accessible alternative.

Verify UI changes with `npm run build` in `frontend` and Playwright browser tests covering the affected states.
