"""python -m cascade          run the demo
python -m cascade workers  run the task workers (started by the demo itself)"""

import sys

if sys.argv[1:] == ["workers"]:
    from .steps import run

    run()
else:
    from .server import serve

    serve()
