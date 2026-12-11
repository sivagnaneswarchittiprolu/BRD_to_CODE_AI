# name: paginate_query
# layer: backend
# purpose: Apply limit/offset pagination to a list or query and return a page.
def paginate_query(items, page: int = 1, size: int = 20):
    start = (page - 1) * size
    return items[start:start + size]
