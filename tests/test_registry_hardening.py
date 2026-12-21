import unittest
from unittest import mock

from scorehalo.backends import registry
from scorehalo.backends.base import BackendError, Capabilities, RecognitionBackend


class _Broken(RecognitionBackend):
    capabilities = Capabilities(name="broken", license="MIT", accepts=("png",))

    @classmethod
    def is_available(cls):
        raise RuntimeError("probe failed")

    def recognize(self, request):
        raise NotImplementedError


class RegistryHardeningTests(unittest.TestCase):
    def test_broken_probe_is_unavailable_not_fatal(self):
        with mock.patch.dict(registry._REGISTRY, {"broken": _Broken}):
            self.assertNotIn("broken", registry.available_backends())
            info = {d["name"]: d for d in registry.describe_backends()}
            self.assertFalse(info["broken"]["available"])

    def test_get_backend_ignores_case_and_whitespace(self):
        self.assertEqual(registry.get_backend("  HOMR ").name, "homr")

    def test_unknown_backend_lists_known_names(self):
        with self.assertRaises(BackendError) as ctx:
            registry.get_backend("nope")
        self.assertIn("homr", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
