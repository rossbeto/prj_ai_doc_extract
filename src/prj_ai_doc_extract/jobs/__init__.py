"""Job/JobItem: one user action that fans out into many units of background work (masterplan §11).

Layers: ``domain`` (pure rules) ← ``services`` (use cases, the only writer of Job/JobItem rows) ← ``api``, ``admin``,
``executors`` and the worker command. Features register an ``ItemHandler`` per job kind in ``registry``; the
executor named by ``JOB_EXECUTOR`` runs the items.
"""
