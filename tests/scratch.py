"""Import before making temporary files: everything a test creates is removed when it exits."""
import atexit, shutil, tempfile

tempfile.tempdir = tempfile.mkdtemp(prefix="ginlay-test-")
atexit.register(shutil.rmtree, tempfile.tempdir, ignore_errors=True)
