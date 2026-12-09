# ASC Language Support for Visual Studio Code

This declarative extension provides syntax highlighting and basic editor behavior for ASC v0.2 source files using the `.asc` suffix.

## Features

- ASC reserved words and predefined identifiers
- Routine and constant-definition names
- Integer and real literals
- String literals and ASC escape sequences
- Nested `/* ... */` block comments
- Arithmetic, comparison, logical, and bitwise operators
- Bracket matching, automatic closing, and block-comment toggling

The extension follows `docs/ASC-Language-Specification-v0.2.md` in the repository root. It provides lexical highlighting only; it does not compile ASC or perform semantic validation.

## Test in an Extension Development Host

1. Open this `editors/vscode-asc` directory as the workspace in Visual Studio Code.
2. Press `F5` and choose **Run ASC Language Extension** if prompted.
3. In the Extension Development Host, open `tests/run/null.asc` from the repository root.
4. Confirm that the language mode shown in the status bar is **ASC**.

Use **Developer: Inspect Editor Tokens and Scopes** from the Command Palette to inspect the TextMate scopes assigned by the grammar.

## Package and install locally

With Node.js and the VS Code Extension Manager installed, run these commands from this directory:

```sh
npx @vscode/vsce package
code --install-extension asc-language-0.1.0.vsix
```

Reload Visual Studio Code after installation.
