"""templates - one module per document family; each fills blanks from person cards.

Importing a family module registers its templates in TEMPLATES.
Add a line here for each new family file.
"""

from corpusgen.plan.templates.base import TEMPLATES  # noqa: F401
from corpusgen.plan.templates import single  # noqa: F401

from corpusgen.plan.templates import clean  # noqa: F401
from corpusgen.plan.templates import multi  # noqa: F401
from corpusgen.plan.templates import special  # noqa: F401
from corpusgen.plan.templates import long  # noqa: F401
from corpusgen.plan.templates import exports  # noqa: F401
