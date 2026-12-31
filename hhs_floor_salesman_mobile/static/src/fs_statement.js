/** @odoo-module **/

import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ListRenderer } from "@web/views/list/list_renderer";

/** The loyalty statement without an entry says so, with the same words and picture as the summary. */
export class FsStatementRenderer extends ListRenderer {
    static template = "hhs_floor_salesman_mobile.StatementRenderer";

    get showNoContentHelper() {
        return !this.props.list.model.hasData();
    }
    // The table of an empty statement is hidden: no columns to size. Odoo did it all the same, and stopped
    // with an error when a phone or tablet was turned and the page became wide.
    freezeColumnWidths() {
        if (!this.showNoContentHelper) {
            super.freezeColumnWidths(...arguments);
        }
    }
}

registry.category("views").add("hhs_fs_statement", { ...listView, Renderer: FsStatementRenderer });
