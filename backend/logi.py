def log_action(cur, user_id, action, details=""):
    """Записывает событие в таблицу logi в той же транзакции, что и само действие.

    action — короткий код события (vhod, zakaz, tovar_udalen ...), details — человекочитаемая подробность.
    Пароли, номера карт и CVV сюда никогда не передаём.
    """
    cur.execute(
        """
        INSERT INTO logi (user_id, username, action, details)
        VALUES (%s, (SELECT username FROM users WHERE id = %s), %s, %s)
        """,
        (user_id, user_id, action, str(details)[:500]),
    )
