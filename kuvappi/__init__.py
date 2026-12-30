__version__ = "0.6.1"

import os

# The engine runs its own threads. Letting the maths library start more of
# them inside each one makes everything several times slower.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")
