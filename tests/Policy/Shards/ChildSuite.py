# each module starts processes in one way that tracking must either follow completely or refuse
KChildSuite = """
=== .gitignore
__pycache__/
=== pytest.ini
[pytest]
=== SampleHelper.py
VALUE = 4
=== cases/one.txt
1
=== StartTool.py
import subprocess, sys
def start(*words, **named):
    subprocess.run([sys.executable, *words], check=True, **named)
=== test_reads.py
from StartTool import start
def test_reads():
    start("-c", "assert open('cases/one.txt').read()")
=== test_imports.py
from StartTool import start
def test_imports():
    start("-c", "import SampleHelper")
=== test_nested.py
from StartTool import start
def test_nested():
    start("-c", "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import os; os.listdir(\\"cases\\")'], check=True)")
=== test_forks.py
from StartTool import start
def test_forks():
    start("-c", "import os\\npid = os.fork()\\nif not pid:\\n open('cases/one.txt').read(); os._exit(0)\\nos.waitpid(pid, 0)")
=== test_cleans.py
import os, tempfile
def test_cleans():
    with tempfile.TemporaryDirectory() as folder:
        os.makedirs(os.path.join(folder, "nested", "deeper"))
=== test_isolated.py
import subprocess, sys
def test_isolated():
    subprocess.run([sys.executable, "-I", "-S", "-c", "open('cases/one.txt').read()"], check=True)
=== test_cleared.py
import subprocess, sys
def test_cleared():
    subprocess.run([sys.executable, "-c", "open('cases/one.txt').read()"], check=True, env={})
=== test_foreign.py
import subprocess
def test_foreign():
    subprocess.run(["git", "--version"], check=True)
=== test_masked.py
import multiprocessing, subprocess, sys
def test_masked():
    worker = multiprocessing.get_context("spawn").Process(target=print)
    worker.start()
    worker.join()
    subprocess.run([sys.executable, "-S", "-c", "open('cases/one.txt').read()"], check=True)
=== test_deep_foreign.py
import subprocess, sys
def test_deep_foreign():
    subprocess.run([sys.executable, "-c", "import subprocess; subprocess.run(['git', '--version'], check=True)"], check=True)
=== test_lingers.py
import subprocess, sys
def test_lingers():
    child = subprocess.Popen([sys.executable, "-c", "print(flush=True); import time; time.sleep(8)"], stdout=subprocess.PIPE)
    child.stdout.read(1)
"""
