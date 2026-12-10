---
name: publish-app
description: Publish the ohmyjob app (a Claude desktop app) into your own Claude account from the plugin's files, stamped with the plugin version, and print its link. Run it again after a plugin update to update the same app. Needs a Claude desktop session, because only there are the artifact tools. Use only when the user types /ohmyjob:publish-app.
disable-model-invocation: true
allowed-tools: Read, Write, Bash(mkdir *), Bash(cp *), mcp__claude-artifacts__publish_files, mcp__claude-artifacts__list_files, mcp__claude-artifacts__get_artifact, mcp__claude-artifacts__read_declaration, mcp__claude-artifacts__declare_capabilities
---

Publish the app now. The project folder is the folder this session was started in; the workspace is its `ohmyjob/` folder, which may not exist yet (this command runs before setup). If the artifact tools `publish_files` and `get_artifact` are not available, this is not a Claude desktop session: say "Open Claude desktop, start a Code-tab session in your JobSearch folder and run /ohmyjob:publish-app there." and stop.

1. Read `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json` and take its `version`.
2. Make the folder `<project>/ohmyjob/.ohmyjob/` (`mkdir -p`). Copy `${CLAUDE_PLUGIN_ROOT}/app/index.html` and `${CLAUDE_PLUGIN_ROOT}/app/app.js` into `<project>/ohmyjob/.ohmyjob/app/` (`mkdir -p`, then `cp`), because `publish_files` may refuse paths outside the working folder. Write the file `<project>/ohmyjob/.ohmyjob/app/app-version.js` with exactly one line: `window.OHMYJOB_APP_VERSION = "<version>";` This is the version stamp; the app compares it with the plugin's version.
3. Read `<project>/ohmyjob/.ohmyjob/app-artifact.json`. If it holds `{"slug": "..."}`, call `get_artifact` with that slug. A missing file, or a slug the account no longer has, means a new artifact.
4. Call `publish_files` with `title` "ohmyjob", `icon` "pipeline", and these files (`as` is the served name, `path` the absolute path on this computer):
   - `index.html`, `app.js` and `app-version.js`, each from `<project>/ohmyjob/.ohmyjob/app/`

   On a rerun first call `list_files` on the slug and keep the served names it shows, then add `slug` and `base_version`: the slug stored in step 3, and the `version` that `get_artifact` returned (the live version). Pass `shared_live` too when `get_artifact` reports a read value other than owner. Never create a second artifact when a stored slug exists.
5. Call `read_declaration` on the slug. If `desktop` is not declared, call `declare_capabilities` with `capabilities` `{"desktop": {}}` and the `base_version` that `read_declaration` returned. (The page's manifest asks for the permissions `full-access` and `notifications`.)
6. Write `{"slug": "<slug>"}` to `<project>/ohmyjob/.ohmyjob/app-artifact.json`.
7. Print the link of the artifact and say: "Click Install, then Allow. After every plugin update, run /ohmyjob:publish-app again and click Allow again: each new version asks once." Do not open or run the app yourself.

A published page is never shared by this command: it stays private to the account.
