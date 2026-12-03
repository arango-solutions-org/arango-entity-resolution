"""
Common Algorithms for Entity Resolution

The Soundex phonetic algorithm, shared by the legacy blocking and
similarity services.
"""


def soundex(name: str) -> str:
    """
    Generate Soundex code for a name
    
    Standard Soundex algorithm implementation used for phonetic matching.
    
    Args:
        name: Input name string
        
    Returns:
        4-character Soundex code
    """
    if not name:
        return "0000"
    
    name = name.upper().strip()
    if not name:
        return "0000"
    
    # Soundex mapping
    soundex_map = {
        'B': '1', 'F': '1', 'P': '1', 'V': '1',
        'C': '2', 'G': '2', 'J': '2', 'K': '2', 'Q': '2', 'S': '2', 'X': '2', 'Z': '2',
        'D': '3', 'T': '3',
        'L': '4',
        'M': '5', 'N': '5',
        'R': '6'
    }
    
    # Keep first letter
    result = name[0]
    
    # Process remaining characters
    for char in name[1:]:
        if char in soundex_map:
            code = soundex_map[char]
            # Don't add consecutive duplicates
            if not result or result[-1] != code:
                result += code
    
    # Remove vowels and H, W, Y (except first letter)
    if len(result) > 1:
        result = result[0] + ''.join(c for c in result[1:] if c.isdigit())
    
    # Pad with zeros or truncate to 4 characters
    result = (result + "000")[:4]
    
    return result
