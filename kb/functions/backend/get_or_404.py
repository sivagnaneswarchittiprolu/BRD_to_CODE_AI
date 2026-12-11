# name: get_or_404
# layer: backend
# purpose: Fetch a record by id from a dict-like store or raise a 404-style error.
class NotFound(Exception): ...
def get_or_404(store: dict, key):
    if key not in store:
        raise NotFound(f"{key} not found")
    return store[key]
