// Render the same vector mark for all Windows shell icon resolutions.
// Node.js, playwright-core and Edge are only needed to regenerate the artwork.
const { chromium } = require('playwright-core');
const fs = require('node:fs');
const path = require('node:path');
(async () => {
  const root = path.resolve(__dirname, '..');
  const svg = fs.readFileSync(path.join(root, 'ui', 'umbrella.svg'), 'utf8');
  const sizes = [16, 20, 24, 28, 32, 40, 48, 56, 64, 72, 80, 96, 128, 160, 192, 256];
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const page = await browser.newPage();
    const frames = await page.evaluate(async ({svg, sizes}) => {
      const img = new Image();
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
      await img.decode();
      const canvas = document.createElement('canvas');
      const ctx = canvas.getContext('2d');
      return sizes.map(size => {
        canvas.width = canvas.height = size;
        ctx.drawImage(img,0,0,size,size);
        return canvas.toDataURL('image/png').split(',')[1];
      });
    }, {svg,sizes});
    const pngs = frames.map(p=>Buffer.from(p,'base64'));
    const header = Buffer.alloc(6 + sizes.length*16);
    header.writeUInt16LE(1,2);
    header.writeUInt16LE(sizes.length,4);
    let offset = header.length;
    sizes.forEach((size,i) => {
      const p = 6 + 16*i;
      header[p] = header[p+1] = size%256;
      header.writeUInt16LE(1,p+4);
      header.writeUInt16LE(32,p+6);
      header.writeUInt32LE(pngs[i].length,p+8);
      header.writeUInt32LE(offset,p+12);
      offset += pngs[i].length;
    });
    fs.writeFileSync(path.join(root,'umbrella.ico'),Buffer.concat([header,...pngs]));
    fs.writeFileSync(path.resolve(process.argv[2] || 'umbrella.png'),pngs.at(-1));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
