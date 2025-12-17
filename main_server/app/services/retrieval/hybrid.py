from collections import defaultdict

def rrf_fuse(dense_results, sparse_results, k=60, w_dense=1.0, w_sparse=1.0):
    """
    dense_results: list[(meta, score)] in rank order
    sparse_results: list[(idx, score)] in rank order
    """
    fused = defaultdict(float)

    for rank, (meta, _) in enumerate(dense_results):
        fused[meta["id"]] += w_dense / (k + rank + 1)

    for rank, (idx, _) in enumerate(sparse_results):
        # idx maps to same meta order
        fused[idx] += w_sparse / (k + rank + 1)

    # return list of ids sorted by fused score
    return sorted(fused.items(), key=lambda x: x[1], reverse=True)