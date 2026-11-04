"""Host-assigned display labels. Opaque IDs remain the routing authority."""


def role_label(role, ordinal):
    title = role.replace('_', ' ').title()
    return title if role == 'lead' and ordinal == 1 else f'{title} {ordinal}'


def agent_names(rows):
    """Creation-ordered records also give historical runs deterministic labels."""
    counts, names = {}, {}
    for row in rows:
        role = row.get('role', 'agent')
        counts[role] = counts.get(role, 0) + 1
        names[row['id']] = row.get('display_name') or role_label(role, counts[role])
    return names
