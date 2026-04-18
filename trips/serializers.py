from rest_framework import serializers


class TripInputSerializer(serializers.Serializer):
    current_location = serializers.CharField(
        max_length=255,
        error_messages={"required": "Current location is required.", "blank": "Current location cannot be blank."},
    )
    pickup_location = serializers.CharField(
        max_length=255,
        error_messages={"required": "Pickup location is required.", "blank": "Pickup location cannot be blank."},
    )
    dropoff_location = serializers.CharField(
        max_length=255,
        error_messages={"required": "Drop-off location is required.", "blank": "Drop-off location cannot be blank."},
    )
    current_cycle_used = serializers.FloatField(
        min_value=0.0,
        max_value=69.9,
        error_messages={
            "required": "Current cycle used (Hrs) is required.",
            "min_value": "Current cycle used cannot be negative.",
            "max_value": "Current cycle used cannot be 70 or more hours (70-hr limit already reached).",
        },
    )

    def validate(self, attrs):
        if attrs.get("pickup_location") == attrs.get("current_location"):
            raise serializers.ValidationError(
                "Pickup location must differ from current location."
            )
        if attrs.get("dropoff_location") == attrs.get("pickup_location"):
            raise serializers.ValidationError(
                "Drop-off location must differ from pickup location."
            )
        return attrs
