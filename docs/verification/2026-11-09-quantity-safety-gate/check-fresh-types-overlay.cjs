// Diagnostic only: use the installed Next route generators with an in-memory
// fresh types directory. Never edit .next, tsconfig, sources, or dependencies.
const path = require('path');
const fs = require('fs');
const crypto = require('crypto');
const Module = require('module');
const { pathToFileURL } = require('url');
const root = path.resolve(__dirname, '../../..');
const frontend = path.join(root, 'frontend');
const req = Module.createRequire(path.join(frontend, 'package.json'));
const ts = req('typescript');
const canonical = value => path.resolve(value).replaceAll('\\', '/').toLowerCase();
const filesToProtect = ['package.json', 'package-lock.json', 'tsconfig.json', 'next-env.d.ts',
  'src/app/login/page.tsx', 'src/app/login/page.test.tsx',
  '.next/types/routes.d.ts', '.next/types/validator.ts',
  '.next/types/app/api/auth/login/route.ts', '.next/types/app/api/auth/logout/route.ts',
  '.next/types/app/api/auth/me/route.ts'];
const hashes = () => Object.fromEntries(filesToProtect.map(name => [name,
  fs.existsSync(path.join(frontend, name))
    ? crypto.createHash('sha256').update(fs.readFileSync(path.join(frontend, name))).digest('hex') : null]));
const before = hashes();
(async () => {
  const config = (await import(pathToFileURL(path.join(frontend, 'next.config.mjs')).href)).default;
  const entries = req('next/dist/build/entries');
  const { PAGE_TYPES } = req('next/dist/lib/page-types');
  const { createValidFileMatcher } = req('next/dist/server/lib/find-page-file');
  const { createRouteTypesManifest } = req('next/dist/server/lib/router-utils/route-types-utils');
  const { generateRouteTypesFile, generateValidatorFile } = req('next/dist/server/lib/router-utils/typegen');
  const appDir = path.join(frontend, 'src/app');
  const pageExtensions = config.pageExtensions || ['tsx', 'ts', 'jsx', 'js'];
  const matcher = createValidFileMatcher(pageExtensions, appDir);
  const { appPaths, layoutPaths, defaultPaths } = await entries.collectAppFiles(appDir, matcher);
  const createMapping = pagePaths => entries.createPagesMapping({
    pagePaths, isDev: false, pagesType: PAGE_TYPES.APP, pageExtensions, appDir, pagesDir: undefined,
  });
  const appMapping = await createMapping(appPaths);
  const layoutMapping = await createMapping(layoutPaths);
  const defaultMapping = await createMapping(defaultPaths);
  const { appRoutes, appRouteHandlers } = entries.processAppRoutes(appMapping, matcher, frontend, true);
  const layoutRoutes = entries.processLayoutRoutes(layoutMapping, frontend, true);
  const slots = entries.combineSlots(entries.extractSlotsFromAppRoutes(appMapping),
    entries.extractSlotsFromDefaultFiles(defaultMapping));
  const virtualTypes = path.join(frontend, '.next/types');
  const routesPath = path.join(virtualTypes, 'routes.d.ts');
  const validatorPath = path.join(virtualTypes, 'validator.ts');
  const manifest = await createRouteTypesManifest({ dir: frontend, pageRoutes: [], appRoutes,
    appRouteHandlers, pageApiRoutes: [], layoutRoutes, slots,
    redirects: config.redirects, rewrites: config.rewrites, validatorFilePath: validatorPath });
  const routes = generateRouteTypesFile(manifest);
  const validator = generateValidatorFile(manifest);
  const virtual = new Map([[canonical(routesPath), routes], [canonical(validatorPath), validator]]);
  const isOldType = file => canonical(file).startsWith(canonical(virtualTypes) + '/');
  const parsed = ts.parseJsonConfigFileContent(
    ts.readConfigFile(path.join(frontend, 'tsconfig.json'), ts.sys.readFile).config, ts.sys, frontend);
  const options = { ...parsed.options, noEmit: true, incremental: false };
  const host = ts.createCompilerHost(options);
  const readFile = host.readFile.bind(host), fileExists = host.fileExists.bind(host);
  const getSourceFile = host.getSourceFile.bind(host);
  host.readFile = file => virtual.has(canonical(file)) ? virtual.get(canonical(file))
    : isOldType(file) ? undefined : readFile(file);
  host.fileExists = file => virtual.has(canonical(file)) || (!isOldType(file) && fileExists(file));
  host.getSourceFile = (file, version, onError, fresh) => virtual.has(canonical(file))
    ? ts.createSourceFile(file, virtual.get(canonical(file)), version, true)
    : isOldType(file) ? undefined : getSourceFile(file, version, onError, fresh);
  const roots = parsed.fileNames.filter(file => !isOldType(file)).concat([routesPath, validatorPath]);
  const program = ts.createProgram(roots, options, host);
  const errors = ts.getPreEmitDiagnostics(program).map(d => ({
    file: d.file && path.relative(root, d.file.fileName), code: d.code,
    line: d.file && d.file.getLineAndCharacterOfPosition(d.start || 0).line + 1,
    message: ts.flattenDiagnosticMessageText(d.messageText, ' '),
  }));
  const after = hashes();
  if (JSON.stringify(before) !== JSON.stringify(after)) throw new Error('Protected source or generated file changed');
  fs.writeFileSync(path.join(__dirname, 'fresh-routes.d.ts.txt'), routes);
  fs.writeFileSync(path.join(__dirname, 'fresh-validator.ts.txt'), validator);
  const result = { mode: 'All configured source/test files with installed Next fresh route types in memory',
    actualNextTypegenCli: false, sourceRoots: roots.length,
    appRoutes: Object.keys(manifest.appRoutes), appRouteHandlers: Object.keys(manifest.appRouteHandlerRoutes),
    errors, protectedFilesUnchanged: true, protectedHashes: after,
    notes: ['No sources or tests excluded', 'Only stale .next/types replaced in memory with current route generation',
      'No dependency installation; no TS config or next-env changes', 'Not full typecheck success while errors remain'] };
  fs.writeFileSync(path.join(__dirname, 'frontend-fresh-types-overlay-result.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(JSON.stringify(result));
  process.exitCode = errors.length ? 2 : 0;
})().catch(error => { console.error(error); process.exitCode = 1; });
