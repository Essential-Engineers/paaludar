import globals from "globals";

export default [{
  files: ["out/**/*.js"],
  languageOptions: { ecmaVersion: "latest", sourceType: "script", globals: globals.browser },
  rules: {
    "no-undef": "error", "no-redeclare": "error", "no-dupe-keys": "error", "no-unreachable": "error",
    "no-unused-vars": ["warn", { args: "none" }],
  },
}];
