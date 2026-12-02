from flask import Flask, request, render_template_string
from queries import QUERIES, TITLES, DESCRIPTIONS, PLAN_HELP, run_query

app = Flask(__name__)

PAGE = """
<!doctype html>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eurovision Tweet Queries</title>
<link rel="stylesheet" href="{{ url_for('static', filename='style.css') }}">
<main>
  <h1>Eurovision 2018 Tweets</h1>
  <p class="subtitle">Pick a query to run it against the MongoDB tweets collection.</p>
  <form>
    <div class="queries">
      {% for n, title in titles.items() %}
        <button name="q" value="{{ n }}" class="c{{ n }} {{ 'picked' if n == picked else '' }}">
          <span class="num">Q{{ n }}</span> {{ title }}
        </button>
      {% endfor %}
    </div>
    <label class="plan-toggle">
      <input type="checkbox" name="plan" value="1" {{ 'checked' if plan else '' }}>
      Show the query plan instead of the results
    </label>
  </form>

  {% if columns %}
    <div class="result c{{ picked }}">
      <div class="result-head">
        <h2>Q{{ picked }}: {{ titles[picked] }}{{ ' (query plan)' if plan else '' }}</h2>
        <span class="meta">{{ rows|length }} rows · {{ '%.2f'|format(seconds) }} s</span>
      </div>
      <p class="description">{{ plan_help if plan else descriptions[picked] }}</p>
      {% if rows %}
        <div class="table-wrap">
          <table>
            <thead><tr>
              {% for c in columns %}
                {# a column is numeric if its first cell is, then its header lines up with the numbers #}
                <th class="{{ 'right' if rows[0][loop.index0] is number else '' }}">{{ c }}</th>
              {% endfor %}
            </tr></thead>
            <tbody>
              {% for row in rows %}
                <tr>
                  {% for cell in row %}
                    {# numbers go right-aligned so the digits line up #}
                    <td class="{{ 'right' if cell is number else '' }}">{{ '' if cell is none else cell }}</td>
                  {% endfor %}
                </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
      {% else %}
        <p class="empty">No results.</p>
      {% endif %}
    </div>
  {% endif %}
</main>
"""


@app.route("/")
def index():
    picked = request.args.get("q")
    plan = request.args.get("plan") == "1"
    columns, rows, seconds = None, [], 0
    if picked in QUERIES:
        columns, rows, seconds = run_query(picked, plan)
    return render_template_string(PAGE, titles=TITLES, descriptions=DESCRIPTIONS, plan_help=PLAN_HELP,
                                  picked=picked, plan=plan, columns=columns, rows=rows, seconds=seconds)


if __name__ == "__main__":
    app.run(port=8000)
