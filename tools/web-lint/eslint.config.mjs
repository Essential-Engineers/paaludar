import globals from "globals";

const rules = {
  "no-undef": "error", "no-redeclare": "error", "no-dupe-keys": "error", "no-unreachable": "error",
  "no-unused-vars": ["warn", { args: "none" }],
};
export default ["js", "mjs"].map((ext) => ({
  files: [`out/**/*.${ext}`],
  languageOptions: { ecmaVersion: "latest", sourceType: ext === "mjs" ? "module" : "script", globals: globals.browser },
  rules,
}));
