/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { ListController } from "@web/views/list/list_controller";

/**
 * On a phone a drop-down opens a search popup. From Add Item it shows its search box
 * straight away, instead of behind the magnifier button.
 */
function showSearchBox(controller) {
    const toggler = controller.searchBarToggler;
    if (!controller.env.inDialog || !toggler.state.isSmall || !document.querySelector(".o_hhs_fs_sheet")) {
        return;
    }
    // fixed values: the phone keyboard resizes the screen, which would hide the box again
    controller.searchBarToggler = {
        state: { isSmall: false, showSearchBar: true },
        component: toggler.component,
        props: { ...toggler.props, isSmall: false, showSearchBar: true },
    };
}

for (const Controller of [KanbanController, ListController]) {
    patch(Controller.prototype, {
        setup() {
            super.setup(...arguments);
            showSearchBox(this);
        },
    });
}
