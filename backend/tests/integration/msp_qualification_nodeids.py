"""Record exact collection identities in the existing isolated MSP JUnit proof."""
from hashlib import sha256


def pytest_collection_modifyitems(items):
    for item in items:
        item.user_properties.append(("m1_nodeid_sha256", sha256(item.nodeid.encode()).hexdigest()))
