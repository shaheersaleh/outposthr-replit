# OutpostHR Chrome Extension

This Manifest V3 extension injects OutpostHR into BambooHR Hiring pages such as:

```text
https://ceoultras.bamboohr.com/hiring/jobs
```

It does not require BambooHR users to install a local PDF viewer, LibreOffice,
Pandoc, Poppler, or other native document tools. The extension talks to the
OutpostHR backend, which handles BambooHR API access and PDF page rendering
through Python/package-managed dependencies.

## Local Load

1. Start the backend:

   ```bash
   npm run dev:backend
   ```

2. Open Chrome extensions:

   ```text
   chrome://extensions
   ```

3. Enable Developer Mode.
4. Click **Load unpacked** and select this `extension` folder.
5. Open a BambooHR Hiring page and use the injected OutpostHR card.

The extension defaults to `http://localhost:4000`. The injected card has an API
field if the backend runs somewhere else.
