"""Isolate the module-level ASGI app before any test imports services.api.main.

Store startup reconciles interrupted jobs. Importing the app during pytest must
never reconcile the running user's database, even when STUDIO_DATA is inherited.
"""
import atexit
import os
import tempfile
import sys

_test_app_data=tempfile.TemporaryDirectory(prefix='comic-pytest-app-')
os.environ['STUDIO_DATA']=_test_app_data.name
os.environ.pop('STUDIO_INFORMATION_ONLY',None)
def _cleanup_test_app():
    module=sys.modules.get("services.api.main")
    if module and hasattr(module,"app"):
        module.app.state.store.engine.dispose()
    _test_app_data.cleanup()

atexit.register(_cleanup_test_app)
