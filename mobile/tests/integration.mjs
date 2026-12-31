import { spawnSync } from 'node:child_process'
const python =
  process.platform === 'win32' ? '../backend/.venv/Scripts/python.exe' : '../backend/.venv/bin/python'
const result = spawnSync(python, ['-X', 'utf8', 'tests/fixture.py'], { stdio: 'inherit' })
if (result.error) throw result.error
process.exitCode = result.status ?? 1
