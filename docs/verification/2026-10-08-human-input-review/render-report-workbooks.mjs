import fs from 'node:fs/promises';
import path from 'node:path';
import { FileBlob, SpreadsheetFile } from '@oai/artifact-tool';

const dir = String.raw`\\wsl.localhost\Ubuntu\home\syou\Projects\formwork-cad\docs\verification\2026-10-08-human-input-review\report-previews`;
for (const [file, views] of [
  ['generic-partial.xlsx', [['Summary', 'A1:C5', 'generic-summary'], ['Details', 'J1:P3', 'generic-reasons']]],
  ['internal-partial.xlsx', [['内訳書', 'A1:L10', 'internal-summary'], ['計算対象外', 'A1:E3', 'internal-excluded']]],
]) {
  const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(path.join(dir,file)));
  console.log((await wb.inspect({kind:'sheet',include:'id,name'})).ndjson);
  for (const [sheetName, range, name] of views) {
    console.log((await wb.inspect({kind:'table',range:`'${sheetName}'!${range}`,include:'values,formulas',tableMaxRows:10,tableMaxCols:12,maxChars:2500})).ndjson);
    const blob = await wb.render({sheetName,range,scale:1.5,format:'png'});
    await fs.writeFile(path.join(dir,name+'.png'),new Uint8Array(await blob.arrayBuffer()));
  }
}
