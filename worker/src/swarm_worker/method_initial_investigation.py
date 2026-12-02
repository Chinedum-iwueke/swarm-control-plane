"""Explicit investigation obligations; retained reviews never become acceptance."""


SCHEMA = 'method-initial-investigation-v1'


def initial_findings(contract, digest, proposal=None):
    catalog = contract['evidence_catalog']
    key = contract['findings_digest']
    binding = catalog.get(key, {})
    if binding.get('schema_version') != SCHEMA:
        return []
    if set(binding) != {'schema_version', 'candidate_id', 'candidate_digest',
                        'source_commit', 'proposal_digest', 'findings',
                        'scientific_approval', 'execution_authority'}:
        raise ValueError('Invalid initial investigation binding')
    if (binding['candidate_id'] != str(contract['candidate_id'])
            or binding['candidate_digest'] != contract['candidate_digest']
            or binding['source_commit'] != contract['base_ref']
            or binding['proposal_digest'] != digest(contract['proposal'])
            or binding['scientific_approval'] is not False
            or binding['execution_authority'] is not False
            or digest(binding) != key):
        raise ValueError('Initial investigation identity mismatch')
    entries = binding['findings']
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        raise ValueError('Initial investigation needs bounded findings')
    seen, findings = set(), []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
                'review_digest', 'subject_digest', 'blocker_index',
                'requirement_ref', 'verification'}:
            raise ValueError('Invalid retained finding reference')
        review = catalog.get(entry['review_digest'])
        subject = catalog.get(entry['subject_digest'])
        if (not isinstance(review, dict) or not isinstance(subject, dict)
                or digest(review) != entry['review_digest']
                or digest(subject) != entry['subject_digest']
                or review.get('subject_digest') != entry['subject_digest']
                or review.get('verdict') != 'reject'):
            raise ValueError('Initial investigation lacks exact rejected review')
        if (subject.get('candidate_id') != str(contract['candidate_id'])
                or subject.get('source_commit') != contract['base_ref']
                or subject.get('review_scope') != 'scientific_requirements'):
            raise ValueError('Initial investigation review subject mismatch')
        index = entry['blocker_index']
        blockers = review.get('blockers')
        if (type(index) is not int or not isinstance(blockers, list)
                or not 0 <= index < len(blockers)
                or not isinstance(blockers[index], str) or not blockers[index].strip()
                or len(blockers[index]) > 4000):
            raise ValueError('Invalid retained blocker')
        if (entry['requirement_ref'] not in contract['requirements']
                or not isinstance(entry['verification'], str)
                or not 1 <= len(entry['verification'].strip()) <= 2000):
            raise ValueError('Initial investigation lacks a declared obligation')
        identity = (entry['review_digest'], index)
        if identity in seen:
            raise ValueError('Duplicate retained finding')
        seen.add(identity)
        findings.append(dict(requirement_ref=entry['requirement_ref'],
            evidence_digest=key, message=blockers[index],
            verification=entry['verification']))
    # A changed proposal must undergo native diagnostics and fresh review, not
    # repeatedly inherit the original rejection as a verdict on new work.
    if proposal is not None and digest(proposal) != binding['proposal_digest']:
        return []
    return findings
