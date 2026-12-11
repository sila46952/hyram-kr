"""Start the frozen GUI or its existing structural-analysis worker."""

import multiprocessing
import sys


if __name__ == '__main__':
    multiprocessing.freeze_support()
    if sys.argv[1:3] == ['-m', 'hyramgui.models.rc_wall_worker']:
        from hyramgui.models.rc_wall_worker import main

        sys.argv = [sys.argv[0], *sys.argv[3:]]
    else:
        from hyramgui.main import main

    main()
