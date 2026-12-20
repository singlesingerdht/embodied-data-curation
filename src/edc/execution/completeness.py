"""判断一个算法的报告是否真的查完了（各子项都已评估或不适用）；和历史检测分数、能不能跑分开。"""


def report_complete(report, algorithm_id=None):
    if report.get('assessment_complete') is False or report.get('coverage_complete') is False:
        return False
    coverage = report.get('check_coverage')
    if coverage is None:
        # Old numeric reports did not record which physical subchecks ran.
        return algorithm_id != 'Numeric_Check'
    if not isinstance(coverage, dict) or coverage.get('coverage_complete') is not True:
        return False
    checks = coverage.get('checks')
    return bool(checks) and all(
        isinstance(check, dict) and check.get('status') in {'evaluated', 'not_applicable'}
        for check in checks)


def report_scope_complete(report):
    """An explicitly selected episode fragment cannot complete the whole episode.

    Missing declarations retain compatibility with existing full-input methods.
    Read the native declaration as well as the envelope so historical records
    with a default scope_complete=True cannot release a partially assessed episode.
    """
    if 'assessment_scope' not in report:
        return True
    scope = report['assessment_scope']
    if not isinstance(scope, dict) or scope.get('whole_episode') is not True:
        return False
    count = scope.get('source_frame_count')
    bounds = scope.get('original_frame_range')
    return (type(count) is int and count > 0 and isinstance(bounds, list)
            and all(type(i) is int for i in bounds) and bounds == [0, count])


def frame_coverage_complete(coverage):
    """Only a nonempty set of consistent, explicitly whole ranges covers a trajectory."""
    if not isinstance(coverage, dict) or coverage.get('scope_complete') is not True:
        return False
    scopes = coverage.get('assessment_scopes')
    return (isinstance(scopes, list) and bool(scopes)
            and all(report_scope_complete({'assessment_scope': s}) for s in scopes)
            and len({s['source_frame_count'] for s in scopes}) == 1)


def frame_coverage(record):
    """Read native and envelope declarations. None preserves legacy unscoped semantics."""
    reports = (record.get('result') or {}).get('reports') or []
    native = [r['assessment_scope'] for r in reports if 'assessment_scope' in r]
    envelope = record.get('input_scope') or {}
    if not native and 'assessment_scopes' not in envelope:
        return None
    declared = envelope.get('assessment_scopes', native)
    scopes = native or (declared if isinstance(declared, list) else [])
    coverage = {'assessment_scopes': scopes, 'scope_complete': record.get('scope_complete', True)}
    # An explicit but contradictory envelope must not upgrade a native fragment.
    coverage['scope_complete'] = (frame_coverage_complete(coverage)
                                  and frame_coverage_complete({**coverage, 'assessment_scopes': declared})
                                  and (not native or native == declared))
    return coverage


def record_complete(record):
    reports = (record.get('result') or {}).get('reports') or []
    coverage = frame_coverage(record)
    return (bool(reports) and record.get('status') == 'completed'
            and record.get('scope_complete', True) is True
            and (coverage is None or coverage['scope_complete'])
            and all(report_complete(report, record['algorithm']['id']) for report in reports))
