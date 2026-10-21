```python
def search_tree(root: TreeNode | None, x: int) -> bool:
    """
    Searches for a value in a binary tree.

    Args:
    root: The root of the binary tree.
    x: The value to search for.

    Returns:
    True if the value is found, False otherwise.
    """
    if root is None:
        # If the tree is empty, the value is not present.
        return False
    
    # If the current node's value matches the target, return True.
    if root.val == x:
        return True
    
    # Recursively search the left and right subtrees.
    return search_tree(root.left, x) or search_tree(root.right, x)