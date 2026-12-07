"""Find the offline Umamo/Kotlin toolchain used by every character build.

Resolution order (first hit wins for each piece):
  1. environment: LIVE2D_JAVA, LIVE2D_UMAMO_COMPILER_CLASSPATH, LIVE2D_UMAMO_RUNTIME_CLASSPATH,
     LIVE2D_UMAMO_DIR (the same names the Hermes live2d-rigger plugin uses);
  2. <project>/.l2d/toolchain.json (machine-specific; written by `l2d toolchain --detect`; an older
     tools/live2d/toolchain.local.json is still read);
  3. detection: JDK 21 under ~/.jdks or JAVA_HOME, the newest matching jars in the Gradle module
     cache, the Umamo checkout (LIVE2D_UMAMO_DIR, else <project>/.l2d/umamo) and its built module
     jars, and extra runtime jars in <project>/.l2d/build-deps. Nothing is downloaded.
"""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from . import PROJECT, STATE

UMAMO_COMMIT = 'bb482b162dd4c7e4b0ddf877ea4a77336cec31b1'
LOCAL = STATE / 'toolchain.json'
_OLD_LOCAL = PROJECT / 'tools/live2d/toolchain.local.json'
DEFAULT_UMAMO = Path(os.environ.get('LIVE2D_UMAMO_DIR') or STATE / 'umamo')
GRADLE = Path.home() / '.gradle/caches/modules-2/files-2.1'
BUILD_DEPS = STATE / 'build-deps'

# artifact (group/name) -> role. Newest cached version of each is used.
COMPILER = ['org.jetbrains.kotlin/kotlin-compiler-embeddable', 'org.jetbrains.kotlin/kotlin-stdlib',
            'org.jetbrains.kotlin/kotlin-script-runtime', 'org.jetbrains.kotlin/kotlin-reflect',
            'org.jetbrains/annotations', 'org.jetbrains.kotlinx/kotlinx-coroutines-core-jvm']
RUNTIME = ['org.jetbrains.kotlin/kotlin-stdlib', 'org.jetbrains.kotlin/kotlin-reflect', 'org.jetbrains/annotations',
           'org.jdom/jdom2', 'org.xerial/sqlite-jdbc', 'org.jetbrains.kotlinx/kotlinx-serialization-core-jvm',
           'org.jetbrains.kotlinx/kotlinx-serialization-json-jvm', 'com.squareup.okio/okio-jvm']


@dataclass
class Toolchain:
    java: str
    compiler: list[str]
    runtime: list[str]
    umamo: str

    @property
    def friend(self) -> Path:
        return Path(self.umamo) / 'app/cli/build/classes/kotlin/jvm/main'

    def problems(self) -> list[str]:
        out = []
        if not Path(self.java).is_file():
            out.append(f'JDK 21 java not found: {self.java} (set LIVE2D_JAVA)')
        for p in self.compiler + self.runtime:
            if not Path(p).exists():
                out.append(f'classpath entry missing: {p}')
        if not any('kotlin-compiler-embeddable' in p for p in self.compiler):
            out.append('no kotlin-compiler-embeddable jar on the compiler classpath')
        if not self.friend.is_dir():
            out.append(f'Umamo cli classes not built: {self.friend}')
        head = umamo_head(Path(self.umamo))
        if head != UMAMO_COMMIT:
            out.append(f'Umamo checkout is at {head}, builds are pinned to {UMAMO_COMMIT}')
        return out


def umamo_head(path: Path) -> str | None:
    try:
        return subprocess.run(['git', '-C', str(path), 'rev-parse', 'HEAD'], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _version_key(v: str):
    return [int(x) if x.isdigit() else x for x in re.split(r'[.-]', v)]


def newest_jar(artifact: str) -> Path | None:
    base = GRADLE / artifact
    if not base.is_dir():
        return None
    name = artifact.split('/')[1]
    best = None
    for vdir in base.iterdir():
        jars = [j for j in vdir.glob(f'*/{name}-{vdir.name}.jar')]
        if jars and (best is None or _version_key(vdir.name) > _version_key(best[0])):
            best = (vdir.name, jars[0])
    return best[1] if best else None


def find_java() -> str:
    for cand in [Path.home() / '.jdks/temurin-21/bin/java',
                 Path(os.environ['JAVA_HOME']) / 'bin/java' if os.environ.get('JAVA_HOME') else None]:
        if cand and cand.is_file():
            return str(cand)
    return shutil.which('java') or 'java'


def detect(umamo: Path = DEFAULT_UMAMO) -> Toolchain:
    compiler = [str(j) for a in COMPILER if (j := newest_jar(a))]
    runtime = [str(p) for p in sorted(BUILD_DEPS.glob('*.jar'))]
    runtime += [str(umamo / 'app/cli/build/classes/kotlin/jvm/main')]
    runtime += [str(p) for p in sorted(umamo.glob('module/*/build/libs/*-jvm.jar'))]
    runtime += [str(j) for a in RUNTIME if (j := newest_jar(a))]
    return Toolchain(java=find_java(), compiler=compiler, runtime=runtime, umamo=str(umamo))


def load() -> Toolchain:
    saved = LOCAL if LOCAL.exists() else _OLD_LOCAL if _OLD_LOCAL.exists() else None
    tc = Toolchain(**json.loads(saved.read_text())) if saved else detect()
    env = os.environ
    if env.get('LIVE2D_JAVA'):
        tc.java = env['LIVE2D_JAVA']
    if env.get('LIVE2D_UMAMO_COMPILER_CLASSPATH'):
        tc.compiler = env['LIVE2D_UMAMO_COMPILER_CLASSPATH'].split(os.pathsep)
    if env.get('LIVE2D_UMAMO_RUNTIME_CLASSPATH'):
        tc.runtime = env['LIVE2D_UMAMO_RUNTIME_CLASSPATH'].split(os.pathsep)
    if env.get('LIVE2D_UMAMO_DIR'):
        tc.umamo = env['LIVE2D_UMAMO_DIR']
    return tc


def save(tc: Toolchain) -> None:
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps(asdict(tc), indent=2) + '\n')


def require() -> Toolchain:
    tc = load()
    bad = tc.problems()
    if bad:
        raise SystemExit('Toolchain not ready:\n  ' + '\n  '.join(bad) +
                         '\nRun: python -m l2d toolchain --detect')
    return tc


def compile_kotlin(tc: Toolchain, sources: list[Path], classes: Path, log=None) -> None:
    classes.mkdir(parents=True, exist_ok=True)
    subprocess.run([tc.java, '-Xmx3g', '-cp', os.pathsep.join(tc.compiler), 'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler',
                    '-no-stdlib', '-no-reflect', f'-Xfriend-paths={tc.friend}', '-jvm-target', '21',
                    '-classpath', os.pathsep.join(tc.runtime), '-d', str(classes), *map(str, sources)],
                   check=True, stdout=log, stderr=log)


def run_main(tc: Toolchain, classes: Path, main: str, args: list[str], heap: str = '4g', log=None, cwd=None) -> None:
    subprocess.run([tc.java, f'-Xmx{heap}', '-cp', os.pathsep.join([str(classes), *tc.runtime]), main, *args],
                   check=True, stdout=log, stderr=log, cwd=cwd)
