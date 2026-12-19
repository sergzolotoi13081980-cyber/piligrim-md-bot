data[field] = int(msg)
            else:
                data[field] = msg

            context.user_data["trip_step"] += 1
            await ask_trip_question(update, context)

        except ValueError:
            await update.message.reply_text(
                "Неверный формат. Попробуйте ещё раз."
            )

        return

    await update.message.reply_text(
        "Выберите нужный пункт меню.",
        reply_markup=user_menu(context.user_data.get("lang", "ru")),
    )


# -------------------- ЗАПУСК БОТА --------------------

def main():
    Thread(target=run_web, daemon=True).start()

    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", handle_text))

    application.add_handler(
        MessageHandler(filters.PHOTO, handle_photo)
    )

    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )

    logger.info("PILIGRIM MD bot is starting...")

    application.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
