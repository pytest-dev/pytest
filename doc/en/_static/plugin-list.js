// Progressively enhance the generated plugin table without fetching any data.
(function () {
  "use strict";

  function enhancePluginList() {
    const table = document.querySelector("table.pytest-plugin-list");
    if (!table || !table.tHead || table.tBodies.length !== 1) {
      return;
    }
    const headers = Array.from(table.tHead.rows[0].cells);
    const body = table.tBodies[0];
    const rows = Array.from(body.rows, (row, index) => {
      const values = Array.from(row.cells, (cell) => cell.textContent.trim());
      return {
        row,
        index,
        values,
        searchText: values.join(" ").toLowerCase(),
      };
    });
    if (headers.length !== 5 || rows.some(({ values }) => values.length !== 5)) {
      return;
    }

    const collator = new Intl.Collator("en", {
      numeric: true,
      sensitivity: "base",
    });
    const dateColumn = 2; // The generated table uses an English month, day, year.
    const monthNames = [
      "Jan", "Feb", "Mar", "Apr", "May", "Jun",
      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ];
    function releaseDate(value) {
      const match = /^(\w{3}) (\d{1,2}), (\d{4})$/.exec(value);
      if (!match) {
        return null;
      }
      const month = monthNames.indexOf(match[1]);
      return month === -1 ? null : Date.UTC(+match[3], month, +match[2]);
    }
    rows.forEach((entry) => {
      entry.date = releaseDate(entry.values[dateColumn]);
    });

    const controls = document.createElement("div");
    controls.className = "pytest-plugin-list-controls";
    const label = document.createElement("label");
    label.htmlFor = "pytest-plugin-list-filter";
    label.textContent = "Filter plugins";
    const filter = document.createElement("input");
    filter.id = label.htmlFor;
    filter.type = "search";
    filter.autocomplete = "off";
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    controls.append(label, filter, status);
    table.id = table.id || "pytest-plugin-list-table";
    filter.setAttribute("aria-controls", table.id);
    (table.closest(".table-wrapper") || table).before(controls);

    function applyFilter() {
      const query = filter.value.trim().toLowerCase();
      let visible = 0;
      rows.forEach((entry) => {
        const matches = entry.searchText.includes(query);
        entry.row.hidden = !matches;
        if (matches) {
          visible += 1;
        }
      });
      status.textContent = `${visible} of ${rows.length} plugins shown`;
    }
    filter.addEventListener("input", applyFilter);
    applyFilter();

    let sortColumn = -1;
    let direction = 1;
    const buttons = headers.map((header, column) => {
      const button = document.createElement("button");
      button.type = "button";
      const title = header.textContent.trim().replaceAll("_", " ");
      button.textContent = title;
      button.addEventListener("click", () => {
        if (sortColumn === column) {
          direction = -direction;
        } else {
          direction = column === dateColumn ? -1 : 1;
        }
        sortColumn = column;
        rows.sort((a, b) => {
          let comparison;
          if (column === dateColumn) {
            // Unknown release dates always follow actual dates, in either direction.
            if (a.date === null || b.date === null) {
              if (a.date !== b.date) {
                return a.date === null ? 1 : -1;
              }
              comparison = 0;
            } else {
              comparison = a.date - b.date;
            }
          } else {
            comparison = collator.compare(a.values[column], b.values[column]);
          }
          // Ties preserve the original order, independent of sort direction.
          return direction * comparison || a.index - b.index;
        });
        const fragment = document.createDocumentFragment();
        rows.forEach(({ row }) => fragment.append(row));
        body.append(fragment);

        headers.forEach((cell, index) => {
          cell.removeAttribute("aria-sort");
          buttons[index].textContent = cell.dataset.columnTitle;
        });
        header.setAttribute("aria-sort", direction === 1 ? "ascending" : "descending");
        button.textContent = title + (direction === 1 ? " ↑" : " ↓");
      });
      header.dataset.columnTitle = title;
      header.replaceChildren(button);
      return button;
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", enhancePluginList);
  } else {
    enhancePluginList();
  }
}());
