# Security

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Use GitHub's private reporting instead: **Security → Report a vulnerability** on
https://github.com/rahmantechspace/parrot. It reaches the maintainer only. You will get an answer within a
week, and a fix or a mitigation plan as soon as the problem is understood.

## What Parrot does with your data

- **API keys** are stored in the operating system's credential store (Windows Credential Manager, macOS
  Keychain) or, when that is not available, in a file in Parrot's data folder readable only by your account.
  They are never written to settings, logs, or crash reports.
- **Audio and text** go only to the AI provider you configured, over HTTPS, and only while you dictate or ask.
  Nothing is sent anywhere else. With offline speech-to-text and a local model, nothing leaves the computer.
- **The screen** is read only when you ask a question about it and only after you granted the permission.
- **No telemetry.** Parrot does not phone home. The only outbound request Parrot makes on its own is the
  optional update check against this repository's GitHub releases, which can be turned off in Settings.

## Supported versions

Security fixes go into the latest release only.
