const path=require('path');const fs=require('fs');const Module=require('module');
const root=path.resolve(__dirname,'../../..');const frontend=path.join(root,'frontend');const req=Module.createRequire(path.join(frontend,'package.json'));const ts=req('typescript');
const files=['src/components/DrawingCoverageReview.tsx','src/components/DrawingCoverageReview.test.tsx','src/app/projects/page.tsx','src/app/projects/page.test.tsx','src/services/api.ts','src/components/spreadsheet/BottomFormworkPanel.tsx','src/__tests__/BottomFormworkPanel.test.tsx','src/components/CalculationModal.tsx','src/hooks/useCalculation.test.tsx','src/types/inputReview.ts','src/components/ApprovalModal.tsx','src/components/ApprovalModal.test.tsx','src/store/useProjectStore.ts','src/store/useProjectStore.test.ts'];
const config=ts.readConfigFile(path.join(frontend,'tsconfig.json'),ts.sys.readFile);
const parsed=ts.parseJsonConfigFileContent(config.config,ts.sys,frontend);
const setup=path.join(frontend,'src/test/setup.ts');
const roots=files.map(f=>path.join(frontend,f));if(fs.existsSync(setup)) roots.push(setup);
// The installed test matchers are included without relying on stale Next route generation.
roots.push(path.join(frontend,'node_modules/@testing-library/jest-dom/types/vitest.d.ts'));
const program=ts.createProgram(roots,{...parsed.options,noEmit:true,incremental:false});
const diagnostics=ts.getPreEmitDiagnostics(program);
const typeResult={passed:diagnostics.length===0,scope:'14 changed frontend files, installed jest-dom matchers and transitive imports',errors:diagnostics.map(d=>({file:d.file?.fileName,line:d.file&&d.start!==undefined?d.file.getLineAndCharacterOfPosition(d.start).line+1:null,message:ts.flattenDiagnosticMessageText(d.messageText,'\n')})),sourceFiles:program.getSourceFiles().length};
fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-types.json'),JSON.stringify(typeResult,null,2)+'\n');console.log(JSON.stringify(typeResult,null,2));
(async()=>{const {ESLint}=req('eslint');const eslint=new ESLint({cwd:frontend});const results=await eslint.lintFiles(files);const report=await (await eslint.loadFormatter('stylish')).format(results);
fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-eslint.txt'),report);const lintResult={passed:results.every(r=>r.errorCount===0),errorCount:results.reduce((n,r)=>n+r.errorCount,0),warningCount:results.reduce((n,r)=>n+r.warningCount,0),files:files};
fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-eslint.json'),JSON.stringify(lintResult,null,2)+'\n');console.log(report||'ESLint: no findings');console.log(JSON.stringify(lintResult));if(!typeResult.passed||!lintResult.passed)process.exitCode=1;})().catch(e=>{console.error(e);process.exitCode=1;});
