import js from "@eslint/js";
import globals from "globals";

const chrome = { chrome: "readonly" };

export default [
  js.configs.recommended,
  {
    files: ["**/*.js"],
    languageOptions: { sourceType: "script" },
  },
  {
    // MV3 service worker
    files: ["chrome-extension/background.js"],
    languageOptions: { globals: { ...globals.serviceworker, ...chrome } },
  },
  {
    // the ohmyjob app page; app-version.js is written by /ohmyjob:publish-app
    files: ["app/app.js"],
    languageOptions: { globals: { ...globals.browser, OHMYJOB_APP_VERSION: "readonly" } },
  },
  {
    // run in a page
    files: ["chrome-extension/bridge.js", "chrome-extension/page.js", "tests/apply/probe_site/common.js"],
    languageOptions: { globals: { ...globals.browser, ...chrome } },
  },
];
