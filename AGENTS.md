# Kotoba Studio frontend

Use Astryx (@astryxdesign/core) as the default design system for all new and revised UI. Use its components for dialogs, buttons, selectors, progress indicators, and feedback whenever available. Follow the existing theme tokens, light and dark modes, and Vietnamese, English, and Japanese translations.

Before implementing a new interface, check Astryx component APIs and use the project's installed version. Keep layouts stable when translations wrap and when installation progress changes. When a primitive is unavailable or breaks a required behavior, document the reason in the code and use an accessible alternative.

Verify UI changes with `npm run build` in `frontend`. Test the affected interaction in Playwright and inspect it with Chrome DevTools MCP when available. Cover Vietnamese, English, Japanese, light/dark themes, desktop/mobile widths, and the relevant loading, empty, error, and completed states. For menus and overlays, check viewport bounds, alignment of all options, keyboard operation, and screenshots. For changing text or progress, check that wrapping does not overlap controls or unexpectedly move adjacent UI. Target the states affected by the change; do not pretend an unrelated matrix test proves the new interaction.

## Coding and response skills

For every Kotoba Studio task, read and apply `.agents/skills/ponytail/SKILL.md` and `.agents/skills/i-have-adhd/SKILL.md`. The user's request to use both is already granted. Keep responses direct and easy to scan; complete the requested work with the smallest correct change. User instructions and higher-priority instructions take precedence when they conflict.

For dependency/API changes, inspect the installed version and check its API through Context7 when available. If Context7 is unavailable, use the installed source or official versioned documentation and report that fallback. Do not assume a newer API works with this project's pinned dependencies.

## Evidence before delivery

- Run focused backend tests for changed logic and the frontend build for UI changes. Run the affected Playwright test and inspect the actual rendered result with Chrome DevTools MCP when those tools are available. Review screenshots visually; a passing DOM assertion alone does not establish good layout.
- Distinguish local runs from CI results. Record the command, environment, and result; if a browser or tool is unavailable, state exactly which check did not run. Do not report a fix as visually verified without seeing the affected state.
- For AI features, use synthetic fixtures to test contracts and failure handling, then validate claims about voice quality, timing, GPU memory, or speed with real Japanese video and the actual installed models on native Windows/RTX 3060. Record input, model revisions, settings, before/after measurements, and observed limitations. Without that hardware run, label model quality and performance unverified rather than claiming the product is fully validated.
- Preserve existing lessons and Windows-native setup. Test migration and fallback paths when changing timing, providers, cached outputs, or media playback.
