import asyncio

from app.config import Settings
from app.content import CONTENT, new_game
from app.context import interpretation_context
from app.engine import describe_scene, execute
from app.llm import LiveModel, ModelError


async def main():
    model = LiveModel(Settings.from_environment())

    try:
        state = new_game()
        text = "趁守卫不注意，翻过旁边的矮墙进去。"
        context = interpretation_context(state, text, [])

        # 第一阶段：模型把自然语言转换成行动提案
        action, metrics = await model.interpret(context)
        print("\n行动提案：")
        print(action.model_dump_json(indent=2))

        # 当前只测试交互，完整的行动分派后续再接
        if action.action_type != "interact":
            print("没有得到交互提案，本次不执行结算。")
            return

        # 第二阶段：程序负责检查、掷骰和修改状态
        updated = state.model_copy(deep=True)
        updated, outcome = execute(state, action)
        print("\n程序结算：", outcome.text)
        print("行动是否被接受：", outcome.accepted)
        print("累计游戏分钟数：", updated.game_minutes)
        print("状态变化：", outcome.changes)

        if outcome.check is not None:
            print("检定明细：")
            print(outcome.check.model_dump_json(indent=2))

        print("结算前位置：", state.location)
        print("结算后位置：", updated.location)
        print("剧情标记：", updated.flags)

        if not outcome.accepted:
            return

        # 第三阶段：根据已确定的结果生成氛围文字
        try:
            flavor, narration_metrics = await model.narrate({
                "scene": {
                    "name": CONTENT["scenes"][updated.location]["name"],
                    "description": describe_scene(updated),
                },
                "settlement": outcome.model_dump(),
            })
            metrics.extend(narration_metrics)
            print("\n氛围叙述：", flavor)
        except ModelError as exc:
            # 叙述失败，仍保留本次已经算出的结果
            print("\n氛围叙述不可用：", exc)

        print("\n调用统计：")
        for item in metrics:
            print(item)

    except ModelError as exc:
        print("模型调用失败：", exc)
    finally:
        await model.close()


if __name__ == "__main__":
    asyncio.run(main())