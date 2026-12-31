def migrate(cr, version):
    """Copy existing 'Use for Promoters' values into the new Floor Salesman flag
    so current dealer dropdowns keep showing the same categories."""
    cr.execute("""
        UPDATE product_category
           SET allowed_group_is_floorsalesman = allowed_group_is_promoter
         WHERE allowed_group_is_promoter IS TRUE
           AND COALESCE(allowed_group_is_floorsalesman, FALSE) = FALSE
    """)
