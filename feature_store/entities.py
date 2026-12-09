from feast import Entity, ValueType

ticker = Entity(
    name="ticker",
    value_type=ValueType.STRING,
    description="Stock ticker symbol"
)

underlying = Entity(
    name="underlying",
    value_type=ValueType.STRING,
    description="Underlying asset for F&O"
)
