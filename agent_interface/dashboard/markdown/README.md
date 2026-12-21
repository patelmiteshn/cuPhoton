# Hermes Markdown renderer

The renderer uses Marked for GitHub-flavored Markdown and DOMPurify with a restricted element/attribute list. Scripts, event handlers, unsafe link protocols and remote images are excluded. Local result images are allowed from runs, tool-artifacts and Rubin assets. Responses are rendered only when their content or status changes, preserving selection between feed polls.

Pinned dependency versions are recorded in dependencies.json and dependency licenses are included here. The checked-in browser bundle is dashboard/hermes-markdown.js; no CDN or browser network dependency is required. Rebuild render.js using the recorded Marked, DOMPurify and esbuild versions with esbuild --bundle --minify --format=iife --platform=browser.
