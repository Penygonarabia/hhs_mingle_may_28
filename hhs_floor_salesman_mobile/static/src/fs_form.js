/** @odoo-module **/

import { Component, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useBus } from "@web/core/utils/hooks";
import { utils } from "@web/core/ui/ui_service";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const { DateTime } = luxon;

/** Units and points of the lines on screen; it only adds up what is already loaded. */
export class FsTotals extends Component {
    static template = "hhs_floor_salesman_mobile.Totals";
    static props = { ...standardWidgetProps };

    get lines() {
        return this.props.record.data.line_ids.records;
    }
    sum(field) {
        return this.lines.reduce((total, line) => total + (line.data[field] || 0), 0);
    }
}

registry.category("view_widgets").add("hhs_fs_totals", { component: FsTotals });

/** The cloud icon at the top as a button at the thumb: it presses that icon, so it is Odoo's own save. */
export class FsSave extends Component {
    static template = "hhs_floor_salesman_mobile.Save";
    static props = { ...standardWidgetProps };

    setup() {
        this.root = useRef("root");
    }
    save() {
        const icon = this.root.el.closest(".o_form_view").querySelector(".o_control_panel .o_form_button_save");
        // a new message comes in place of the one still on screen, not under it
        this.props.record._closeInvalidFieldsNotification();
        if (icon.disabled) {
            // a missing field switches the icon off: say which one, as Odoo does on the first try
            this.props.record.checkValidity({ displayNotification: true });
        } else {
            icon.click();
        }
    }
}

registry.category("view_widgets").add("hhs_fs_save", { component: FsSave });

/** On a phone, after Odoo's own save: a green notice at the top of the page, and the page moves up to it. */
export class FsFormController extends FormController {
    static template = "hhs_floor_salesman_mobile.FormView";

    setup() {
        super.setup();
        this.fsSaved = useState({ id: false, time: "" });
        // told while a field is being typed in, before the record itself knows
        this.fsTyping = useState({ on: false });
        useBus(this.model.bus, "FIELD_IS_DIRTY", (ev) => (this.fsTyping.on = ev.detail));
    }
    /** One button at the thumb: Save while something is not saved yet, then Submit; see fs_form.scss. */
    get className() {
        const { isNew, dirty } = this.model.root;
        return { ...super.className, o_hhs_fs_unsaved: isNew || dirty || this.fsTyping.on };
    }
    /** It stays until something is changed, so it never stands above entries that are not saved. */
    get savedNotice() {
        const { resId, dirty, data } = this.model.root;
        if (!this.env.isSmall || !resId || resId !== this.fsSaved.id || dirty) {
            return false;
        }
        return {
            title: _t("Saved at %s", this.fsSaved.time),
            // only a sale has a second step
            next: data.state === "draft" && "invoice_no" in data ? _t("Press Submit when the sale is complete.") : "",
        };
    }
    async save() {
        const saved = await super.save(...arguments);
        if (saved && this.env.isSmall) {
            Object.assign(this.fsSaved, { id: this.model.root.resId, time: DateTime.local().toFormat("HH:mm") });
            this.rootRef.el?.querySelector(".o_content")?.scrollTo({ top: 0 });
        }
        return saved;
    }
    async beforeExecuteActionButton() {
        this.fsSaved.id = false;
        return super.beforeExecuteActionButton(...arguments);
    }
}

/** On a phone the messages section is left out before the page is built, so nothing is loaded for it. */
registry.category("views").add("hhs_fs_form", {
    ...formView,
    Controller: FsFormController,
    props(genericProps, view) {
        if (utils.isSmall()) {
            genericProps.arch.querySelectorAll(".oe_chatter").forEach((node) => node.remove());
        }
        return formView.props(genericProps, view);
    },
});
