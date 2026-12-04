// Render the print-and-play HTML pages to PDF with Playwright's Chromium.
// Usage: node web/pnp_pdf.js <out-dir> <page.html>...   (python -m echoes.pnp runs this)
const path = require("path");
const { chromium } = require("playwright");

(async () => {
  const [outDir, ...files] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage();
  for (const f of files) {
    await page.goto("file://" + path.resolve(f));
    await page.evaluate(() => document.fonts.ready);
    const out = path.join(outDir, path.basename(f).replace(/\.html$/, ".pdf"));
    await page.pdf({ path: out, preferCSSPageSize: true, printBackground: true });
    console.log("wrote", out);
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
