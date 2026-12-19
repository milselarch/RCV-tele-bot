import inspect
import unittest

from handlers.chat_context_handlers import BaseContextHandler


def get_all_subclasses(cls: type) -> list[type]:
    subclasses = []
    for subclass in cls.__subclasses__():
        subclasses.append(subclass)
        subclasses.extend(get_all_subclasses(subclass))
    return subclasses


class TestContextHandlerSignatures(unittest.TestCase):
    """
    Ensures every BaseContextHandler subclass overrides the abstract
    methods with the same parameters (names, kinds, order) as the base.
    inspect.signature follows __wrapped__, so decorated methods are
    still checked against their real signature.
    """
    def test_overrides_match_base_signature(self):
        abstract_methods = BaseContextHandler.__abstractmethods__
        subclasses = get_all_subclasses(BaseContextHandler)
        self.assertGreater(len(subclasses), 0)

        for subclass in subclasses:
            for method_name in abstract_methods:
                with self.subTest(cls=subclass.__name__, method=method_name):
                    base_params = list(inspect.signature(
                        getattr(BaseContextHandler, method_name)
                    ).parameters.values())
                    sub_params = list(inspect.signature(
                        getattr(subclass, method_name)
                    ).parameters.values())

                    self.assertEqual(
                        [(p.name, p.kind) for p in sub_params],
                        [(p.name, p.kind) for p in base_params],
                        f"{subclass.__name__}.{method_name} signature "
                        f"does not match BaseContextHandler.{method_name}"
                    )


if __name__ == '__main__':
    unittest.main()
