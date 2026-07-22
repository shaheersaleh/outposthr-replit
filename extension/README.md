# OutpostHR Browser Extension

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

2. Open your browser extension page:

   ```text
   Chrome/Edge/Brave/Arc: chrome://extensions or edge://extensions
   Firefox: about:debugging#/runtime/this-firefox
   ```

3. Enable Developer Mode or temporary add-on loading.
4. Load this `extension` folder as an unpacked/temporary extension.
5. Open a BambooHR Hiring page and use the injected OutpostHR card.

The extension defaults to `http://localhost:4000`. The injected card has an API
field if the backend runs somewhere else.

## Browser Notes

- Chromium browsers use the Manifest V3 service worker.
- Firefox can use the same source through the Manifest V3 background script
  fallback.
- Safari requires packaging the same source with Apple's Safari Web Extension
  packager/Xcode flow before installation.
