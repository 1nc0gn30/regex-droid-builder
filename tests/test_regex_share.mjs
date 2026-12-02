import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const RegexShare = require('../public/regex_share.js');

test('isValidPattern accepts compilable patterns, rejects junk', () => {
  assert.equal(RegexShare.isValidPattern('^[\\w.+-]+@[\\w-]+\\.[a-zA-Z]{2,}$'), true);
  assert.equal(RegexShare.isValidPattern('(a+)+$'), true);
  assert.equal(RegexShare.isValidPattern('([a-z'), false);
  assert.equal(RegexShare.isValidPattern(''), false);
  assert.equal(RegexShare.isValidPattern('a\nb'), false);
  assert.equal(RegexShare.isValidPattern('a'.repeat(501)), false);
  assert.equal(RegexShare.isValidPattern(null), false);
});

test('isValidFlags accepts ims subsets only', () => {
  assert.equal(RegexShare.isValidFlags(''), true);
  assert.equal(RegexShare.isValidFlags('gi'), false);
  assert.equal(RegexShare.isValidFlags('ims'), true);
  assert.equal(RegexShare.isValidFlags('imsx'), false);
});

test('parseRegexView reads pattern+flags+lang, drops invalid', () => {
  assert.deepEqual(
    RegexShare.parseRegexView('?pattern=%5Cd%2B&flags=im&lang=rust'),
    { pattern: '\\d+', flags: 'im', lang: 'rust' }
  );
  assert.equal(RegexShare.parseRegexView('?pattern=([a-z&flags=zz&lang=cobol'), null);
  assert.deepEqual(RegexShare.parseRegexView('?lang=go'), { lang: 'go' });
  assert.equal(RegexShare.parseRegexView(''), null);
});

test('buildRegexQuery round-trips through parseRegexView', () => {
  const o = { pattern: '^\\d{3}-\\d{4}$', flags: 'm', lang: 'python' };
  assert.deepEqual(RegexShare.parseRegexView(RegexShare.buildRegexQuery(o)), o);
});

test('buildRegexQuery drops invalid values silently', () => {
  assert.equal(RegexShare.buildRegexQuery({ pattern: '([bad', flags: 'zzz', lang: 'cobol' }), '');
  assert.ok(RegexShare.buildRegexQuery({ pattern: 'abc' }).includes('pattern=abc'));
});
