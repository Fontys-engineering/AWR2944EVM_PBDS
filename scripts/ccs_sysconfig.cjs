const {spawnSync} = require('node:child_process');
const path = require('node:path');

// CCS asks for each project's generated-file list before writing its makefiles.
// Keep those queries single-core: listing both cores makes it compile the other
// core's sources with the wrong compiler. Actual generation must be paired so
// SysConfig can calculate the shared IPC layout.
const split = process.argv.indexOf('--');
if (split < 0) throw new Error('Expected wrapper options followed by -- and SysConfig arguments');
const options = {};
for (let i = 2; i < split; i += 2) options[process.argv[i]] = process.argv[i + 1];
const cli = options['--cli'];
const core = options['--core'];
const root = options['--root'];
if (!cli || !root || !['mss', 'dss'].includes(core)) throw new Error('Expected --cli, --root and --core mss|dss');
let args = process.argv.slice(split + 1);
if (!args.includes('--listGeneratedFiles') && !args.includes('--listReferencedFiles')) {
    // Let each context choose its compiler, as in the paired prebuild.
    args = args.filter((arg, i, all) => arg !== '--compiler' && all[i - 1] !== '--compiler');
    const other = core === 'mss' ? 'dss' : 'mss';
    const folder = path.join(root, 'Radar_Program_' + other, other);
    args.push('--script', path.join(folder, other + '.syscfg'),
        '--context', other === 'mss' ? 'r5fss0-0' : 'c66ss0',
        '--output', path.join(folder, other + 'generated'));
}
const result = spawnSync(process.execPath, [cli, ...args], {stdio: 'inherit'});
if (result.error) { console.error(result.error.message); process.exit(1); }
process.exit(result.status === null ? 1 : result.status);
