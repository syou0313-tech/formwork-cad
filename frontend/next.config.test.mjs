import assert from 'node:assert/strict';
import test from 'node:test';
import config from './next.config.mjs';

test('all frontend paths receive security headers and omit x-powered-by', async () => {
    assert.equal(config.poweredByHeader, false);
    const rules = await config.headers();
    assert.equal(rules.length, 1);
    assert.equal(rules[0].source, '/:path*');
    assert.deepEqual(Object.fromEntries(rules[0].headers.map(({ key, value }) => [key.toLowerCase(), value])), {
        'strict-transport-security': 'max-age=31536000',
        'x-content-type-options': 'nosniff',
        'x-frame-options': 'DENY',
        'referrer-policy': 'strict-origin-when-cross-origin',
    });
});

test('API proxy destination and long upload limits remain configured', async () => {
    assert.deepEqual(await config.rewrites(), [{
        source: '/api/:path*',
        destination: `${process.env.BACKEND_INTERNAL_URL || 'http://backend:8000'}/api/:path*`,
    }]);
    assert.equal(config.experimental.proxyTimeout, 15 * 60 * 1000);
    assert.equal(config.experimental.middlewareClientMaxBodySize, 101 * 1024 * 1024);
});
