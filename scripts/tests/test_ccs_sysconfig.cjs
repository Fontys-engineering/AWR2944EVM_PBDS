const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const wrapper = path.resolve(__dirname, '../ccs_sysconfig.cjs');
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'ccs-sysconfig-'));
const cli = path.join(folder, 'fixture.cjs');
fs.writeFileSync(cli, 'console.log(JSON.stringify(process.argv.slice(2))); process.exit(process.argv.includes("--fail") ? 3 : 0);');
test.after(() => fs.rmSync(folder, {recursive: true, force: true}));
function run(core, args) {
    const result = spawnSync(process.execPath, [wrapper, '--cli', cli, '--core', core,
        '--root', folder, '--', ...args], {encoding: 'utf8'});
    assert.ifError(result.error);
    return {status: result.status, args: JSON.parse(result.stdout)};
}
for (const query of ['--listGeneratedFiles', '--listReferencedFiles']) {
    test(query + ' preserves only the requesting core', () => {
        const args = ['--script', 'mss.syscfg', '--compiler', 'ticlang', query];
        assert.deepEqual(run('mss', args), {status: 0, args});
    });
}
for (const core of ['mss', 'dss']) {
    test(core + ' generation adds the other core and lets contexts choose compilers', () => {
        const result = run(core, ['--script', core + '.syscfg', '--compiler', 'ccs']);
        const other = core === 'mss' ? 'dss' : 'mss';
        const dir = path.join(folder, 'Radar_Program_' + other, other);
        assert.equal(result.status, 0);
        assert.deepEqual(result.args, ['--script', core + '.syscfg', '--script',
            path.join(dir, other + '.syscfg'), '--context',
            other === 'mss' ? 'r5fss0-0' : 'c66ss0', '--output', path.join(dir, other + 'generated')]);
    });
}
test('propagates SysConfig failures', () => assert.equal(run('mss', ['--fail']).status, 3));
