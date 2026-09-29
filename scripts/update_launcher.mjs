import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { dirname, delimiter, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const directory = dirname(fileURLToPath(import.meta.url));
let install;
try {
  install = JSON.parse(readFileSync(join(directory, '.liquid-agent-install.json'), 'utf8'));
  if (install.schema_version !== 1 || !install.repo_root || !install.python || !install.user_data_dir) {
    throw new Error('invalid installation receipt');
  }
} catch (error) {
  console.error(`Liquid Agent cannot read its installation receipt: ${error.message}`);
  process.exit(1);
}

const environment = {
  ...process.env,
  LIQUID_AGENT_PYTHON: install.python,
  LIQUID_AGENT_ALREADY_IN_ENV: '1',
  LIQUID_AGENT_COMMAND_DIR: directory,
  LIQUID_AGENT_USER_DATA_DIR: install.user_data_dir,
  LIQUID_AGENT_INSTALLED_USER_DATA: '1',
};
if (install.managed_app_root) {
  delete environment.VIRTUAL_ENV;
  const python = resolve(install.python);
  const versions = resolve(install.managed_app_root, 'versions') + sep;
  const normalize = (value) => process.platform === 'win32' ? value.toLowerCase() : value;
  if (normalize(python).startsWith(normalize(versions))) {
    environment.VIRTUAL_ENV = dirname(dirname(install.python));
  }
}
const inheritedPath = Object.entries(environment).find(([name]) => name.toLowerCase() === 'path')?.[1] || '';
for (const name of Object.keys(environment)) if (name.toLowerCase() === 'path') delete environment[name];
environment.PATH = [dirname(process.execPath), dirname(install.python), inheritedPath].filter(Boolean).join(delimiter);
if (environment.OPENAI_API_KEY !== undefined) {
  environment.LIQUID_AGENT_INHERITED_OPENAI_API_KEY = environment.OPENAI_API_KEY;
}
const launcher = join(install.repo_root, 'frontend', 'bin', 'liquid-agent.mjs');
const child = spawn(process.execPath, [launcher, ...process.argv.slice(2)], { env: environment, stdio: 'inherit' });
child.on('error', (error) => { console.error(`Liquid Agent could not start: ${error.message}`); process.exit(1); });
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
child.on('exit', (code) => process.exit(code ?? 1));
