"""Шаг 4. Выполняет план по шагам. При ошибке останавливается и честно говорит, что уже сделано."""
from altegio import WAITING_LIST_ID, Altegio
from rules import Plan


async def execute(plan: Plan, alt: Altegio) -> str:
    done, balance = [], ""
    try:
        appt = await alt.find_appointment(plan.client, plan.visit_date, plan.time)
        for st in plan.steps:
            if st.kind == "set_promo":
                await alt.set_promo_prices(appt, st.args["price"])
            elif st.kind == "pay_deposit":
                await alt.pay_with_deposit(appt, st.args["amount"])
            elif st.kind == "pay_account":
                await alt.pay_with_account(appt, st.args["method"], st.args["amount"])
            elif st.kind == "pay_membership":
                balance = await alt.pay_with_membership(appt)
            elif st.kind == "create_certificate":
                await alt.create_certificate(appt.client_id, st.args["amount"], st.args["method"])
            elif st.kind == "create_next":
                a = st.args
                master = appt.team_member_id
                if not await alt.is_master_free(master, a["service"], a["dt"]):
                    master = int(WAITING_LIST_ID)  # мастер занят, ставим в «Лист ожидания»
                    st.text += " (мастер занят: Лист ожидания)"
                comment = a["comment_template"].replace("{balance}", balance).strip()
                await alt.create_appointment(appt, master, a["service"], a["dt"], comment, "waiting")
            done.append("✅ " + st.text)
    except Exception as e:  # noqa: BLE001
        done.append(f"❌ Остановился: {e}")
        done.append("Уже сделанное выше нужно проверить в Altegio вручную.")
    return "\n".join(done)
