| Режим | hit@3 | MRR@3 | Витоки | Питань у знаменнику | Фактичний режим |
|---|---|---|---|---|---|
| keyword | 0.643 | 0.524 | 0 | 14 | keyword |
| vector | 0.714 | 0.583 | 0 | 14 | vector |
| hybrid | 0.643 | 0.571 | 0 | 14 | hybrid |
| hybrid+rerank | 0.929 | 0.81 | 0 | 14 | hybrid+rerank |

Дослід E5 (режим vector): з префіксами `query:`/`passage:` і без них

| Варіант | hit@3 | MRR@3 |
|---|---|---|
| з префіксами | 0.714 | 0.583 |
| без префіксів | 0.643 | 0.571 |

Розбіжності між режимами (питання, де hit@3 відрізняється):

- q05: keyword=✗, vector=✗, hybrid=✗, hybrid+rerank=✓ | keyword: ['forum-tips#note', 'forum-tips#queue', 'loan-rules-2026#year-end']; vector: ['forum-tips#note', 'forum-tips#timing', 'forum-tips#queue']; hybrid: ['forum-tips#note', 'forum-tips#queue', 'loan-rules-2026#year-end']; hybrid+rerank: ['lost-books#law', 'forum-tips#note', 'lost-books#replace']
- q09: keyword=✗, vector=✓, hybrid=✗, hybrid+rerank=✓ | keyword: ['forum-tips#note', 'loan-rules-2026#renewal', 'loan-rules-2026#textbooks']; vector: ['e-resources#files', 'forum-tips#note', 'e-resources#prohibited']; hybrid: ['forum-tips#note', 'loan-rules-2026#renewal', 'e-resources#files']; hybrid+rerank: ['e-resources#files', 'forum-tips#note', 'e-resources#prohibited']
- q11: keyword=✗, vector=✗, hybrid=✗, hybrid+rerank=✓ | keyword: ['debts#suspension', 'lost-books#law', 'loan-rules-2026#renewal']; vector: ['forum-tips#timing', 'forum-tips#note', 'loan-rules-2026#textbooks']; hybrid: ['loan-rules-2026#textbooks', 'debts#night', 'loan-rules-2026#renewal']; hybrid+rerank: ['loan-rules-2026#high-demand', 'loan-rules-2026#textbooks', 'forum-tips#timing']
- q14: keyword=✗, vector=✗, hybrid=✗, hybrid+rerank=✓ | keyword: ['forum-tips#note', 'debts#night', 'loan-rules-2026#renewal']; vector: ['forum-tips#note', 'debts#night', 'forum-tips#queue']; hybrid: ['forum-tips#note', 'debts#night', 'forum-tips#queue']; hybrid+rerank: ['forum-tips#note', 'loan-rules-2026#fiction-science', 'loan-rules-2026#high-demand']
