"""按读者目的组织的中英文指南导航。

网站按读者想做的事（教程、操作指南、参考、原理说明）组织指南。两种语言都有的页面列在
PAIRS 里，只有一份共用正文的页面列在 SHARED 里。新增页面要加进其中一个集合、对应的
NAVIGATION 菜单和某个 toctree；菜单指向不存在的页面时构建直接失败。
"""
from pathlib import Path

PAIRS = {
    'how-to/SELECTION': 'how-to/SELECTION.en',
    'reference/CLI': 'reference/CLI.en',
    'reference/EVIDENCE_AND_SCOPE': 'reference/EVIDENCE_AND_SCOPE.en',
    'index': 'index.en',
    'how-to/index': 'how-to/index.en',
    'reference/index': 'reference/index.en',
    'explanation/index': 'explanation/index.en',
    'tutorial/QUICKSTART.zh-CN': 'tutorial/QUICKSTART',
    'how-to/DATA_AND_ROBOT.zh-CN': 'how-to/DATA_AND_ROBOT',
    'how-to/RUN_AND_SELECT.zh-CN': 'how-to/RUN_AND_SELECT',
    'how-to/ALGORITHM_PLUGIN.zh-CN': 'how-to/ALGORITHM_PLUGIN',
    'how-to/ALGORITHM_INTEGRATION.zh-CN': 'how-to/ALGORITHM_INTEGRATION',
    'how-to/READER_PLUGIN.zh-CN': 'how-to/READER_PLUGIN',
    'how-to/SCENE_MODELS.zh-CN': 'how-to/SCENE_MODELS',
    'reference/DATA_AND_ROBOTS.zh-CN': 'reference/DATA_AND_ROBOTS',
    'reference/ALGORITHMS.zh-CN': 'reference/ALGORITHMS',
    'reference/VALUE_ALGORITHMS.zh-CN': 'reference/VALUE_ALGORITHMS',
    'reference/POLICY_VALUE.zh-CN': 'reference/POLICY_VALUE',
    'reference/MODEL_ENVIRONMENTS.zh-CN': 'reference/MODEL_ENVIRONMENTS',
    'reference/OUTPUTS.zh-CN': 'reference/OUTPUTS',
    'explanation/ARCHITECTURE.zh-CN': 'explanation/ARCHITECTURE',
    'explanation/QUALITY_VALIDATION.zh-CN': 'explanation/QUALITY_VALIDATION',
    'experiments/index': 'experiments/index.en',
    'experiments/X1PRO_CABINET_CURATION.zh-CN': 'experiments/X1PRO_CABINET_CURATION',
}
SHARED = {
    'project/DOCUMENTATION',
    'search',
    'genindex',
}
TOP_LINKS = {
    'zh-CN': [
        ('tutorial/QUICKSTART.zh-CN', '教程'),
        ('how-to/index', '操作指南'),
        ('reference/index', '参考'),
        ('explanation/index', '说明'),
        ('experiments/index', '实验'),
    ],
    'en': [
        ('tutorial/QUICKSTART', 'Tutorial'),
        ('how-to/index.en', 'How-to'),
        ('reference/index.en', 'Reference'),
        ('explanation/index.en', 'Explanation'),
        ('experiments/index.en', 'Experiments'),
    ],
}
NAVIGATION = {
    'zh-CN': [
        {'title': '教程', 'items': [
            ('tutorial/QUICKSTART.zh-CN', '快速开始'),
        ]},
        {'title': '操作指南', 'index': 'how-to/index', 'items': [
            ('how-to/DATA_AND_ROBOT.zh-CN', '数据与机器人配置'),
            ('how-to/RUN_AND_SELECT.zh-CN', '算法运行'),
            ('how-to/SCENE_MODELS.zh-CN', '场景模型安装与调用'),
            ('how-to/SELECTION', '筛选与导出'),
            ('how-to/ALGORITHM_PLUGIN.zh-CN', '算法扩展'),
            ('how-to/ALGORITHM_INTEGRATION.zh-CN', '算法接入与内化'),
            ('how-to/READER_PLUGIN.zh-CN', '读取器扩展'),
        ]},
        {'title': '参考', 'index': 'reference/index', 'items': [
            ('reference/DATA_AND_ROBOTS.zh-CN', '数据格式与机器人配置'),
            ('reference/ALGORITHMS.zh-CN', 'Data Quality（数据质量）'),
            ('reference/VALUE_ALGORITHMS.zh-CN', 'Task Value（任务价值）'),
            ('reference/POLICY_VALUE.zh-CN', 'Policy Value（策略价值）'),
            ('reference/MODEL_ENVIRONMENTS.zh-CN', '模型环境与依赖'),
            ('reference/OUTPUTS.zh-CN', '输出对象与接口'),
            ('reference/CLI', '命令行'),
            ('reference/EVIDENCE_AND_SCOPE', '检查范围与证据参数'),
        ]},
        {'title': '说明', 'index': 'explanation/index', 'items': [
            ('explanation/QUALITY_VALIDATION.zh-CN', '研究依据与验证'),
            ('explanation/ARCHITECTURE.zh-CN', '框架设计'),
        ]},
        {'title': '实验与基准', 'index': 'experiments/index', 'items': [
            ('experiments/X1PRO_CABINET_CURATION.zh-CN', 'X1 Pro 五任务柜门取物筛选'),
        ]},
        {'title': '项目与维护', 'items': [
            ('project/DOCUMENTATION', '文档维护与发布'),
        ]},
    ],
    'en': [
        {'title': 'Tutorial', 'items': [
            ('tutorial/QUICKSTART', 'Quick start'),
        ]},
        {'title': 'How-to guides', 'index': 'how-to/index.en', 'items': [
            ('how-to/DATA_AND_ROBOT', 'Data and Robot Configuration'),
            ('how-to/RUN_AND_SELECT', 'Run Algorithms'),
            ('how-to/SCENE_MODELS', 'Scene model setup'),
            ('how-to/SELECTION.en', 'Select and export data'),
            ('how-to/ALGORITHM_PLUGIN', 'Algorithm Plugins'),
            ('how-to/ALGORITHM_INTEGRATION', 'Algorithm Integration and Internalization'),
            ('how-to/READER_PLUGIN', 'Reader Plugins'),
        ]},
        {'title': 'Reference', 'index': 'reference/index.en', 'items': [
            ('reference/DATA_AND_ROBOTS', 'Data formats and robot configuration'),
            ('reference/ALGORITHMS', 'Data Quality'),
            ('reference/VALUE_ALGORITHMS', 'Task Value'),
            ('reference/POLICY_VALUE', 'Policy Value'),
            ('reference/MODEL_ENVIRONMENTS', 'Model environments'),
            ('reference/OUTPUTS', 'Output objects and interfaces'),
            ('reference/CLI.en', 'Command line'),
            ('reference/EVIDENCE_AND_SCOPE.en', 'Scope and evidence'),
        ]},
        {'title': 'Explanation', 'index': 'explanation/index.en', 'items': [
            ('explanation/QUALITY_VALIDATION', 'Research and validation'),
            ('explanation/ARCHITECTURE', 'Framework structure and design'),
        ]},
        {'title': 'Experiments', 'index': 'experiments/index.en', 'items': [
            ('experiments/X1PRO_CABINET_CURATION', 'X1 Pro 5-Task Cabinet Curation'),
        ]},
        {'title': 'Project', 'items': [
            ('project/DOCUMENTATION', 'Documentation maintenance'),
        ]},
    ],
}


def _check_targets(app):
    """Fail the build when a menu points at a page that does not exist."""
    docs = set(PAIRS) | set(PAIRS.values()) | (SHARED - {'search', 'genindex'})
    for _locale, groups in NAVIGATION.items():
        for group in groups:
            docs.update(group.get('index', '').split())
            docs.update(doc for doc, _title in group['items'])
    for doc in TOP_LINKS['zh-CN'] + TOP_LINKS['en']:
        docs.add(doc[0])
    docs.discard('')
    missing = [doc for doc in sorted(docs) if not any(
        (Path(app.srcdir) / f'{doc}{suffix}').is_file() for suffix in ('.md', '.rst'))]
    if missing:
        raise RuntimeError(f'site_navigation: missing pages: {missing}')


def page_context(app, pagename, templatename, context, doctree):
    english = pagename in PAIRS.values()
    locale = 'en' if english else 'zh-CN'
    pathto = context['pathto']
    if pagename in PAIRS:
        counterparts = {'zh-CN': pagename, 'en': PAIRS[pagename]}
    elif english:
        counterparts = {'zh-CN': next(k for k, v in PAIRS.items() if v == pagename), 'en': pagename}
    else:
        counterparts = {'zh-CN': pagename, 'en': pagename}

    def address(doc, lang):
        href = pathto(doc)
        return href.split('#', 1)[0] + '?lang=' + lang if doc in SHARED else href

    navigation = {}
    for lang, groups in NAVIGATION.items():
        navigation[lang] = [
            {
                'title': group['title'],
                'href': address(group['index'], lang) if 'index' in group else '',
                'items': [
                    {'href': address(doc, lang), 'title': title, 'active': doc == pagename}
                    for doc, title in group['items']
                ],
            } for group in groups
        ]
    top_navigation = {
        lang: [
            {'href': address(doc, lang), 'title': title, 'active': doc == pagename}
            for doc, title in TOP_LINKS[lang]
        ] for lang in TOP_LINKS
    }
    context.update(
        language=locale,
        edc_locale=locale,
        edc_shared_page=pagename not in PAIRS and not english,
        edc_navigation=navigation,
        edc_top_navigation=top_navigation,
        edc_language_links={lang: address(doc, lang) for lang, doc in counterparts.items()},
        edc_home_links={'zh-CN': pathto('index'), 'en': pathto('index.en')},
        edc_search_links={lang: address('search', lang) for lang in ('zh-CN', 'en')},
        edc_page_names=counterparts,
        edc_current_docname=pagename,
        edc_shared_pages=sorted(SHARED),
        edc_page_pairs=[[zh, en] for zh, en in PAIRS.items()],
        root_doc='index.en' if english else 'index',
    )
    # The original toctree discovers every page; visible navigation is locale-specific.
    context['parents'] = []
    if english:
        context['_'] = lambda message: message
        context['theme_search_bar_text'] = 'Search EDC…'


def setup(app):
    # The theme renders navbar/sidebar components in its priority-500 handler.
    app.connect('builder-inited', _check_targets)
    app.connect('html-page-context', page_context, priority=400)
    return {'version': '2', 'parallel_read_safe': True, 'parallel_write_safe': True}
