#ifndef __SERVO_H
#define __SERVO_H
#include <stdint.h>

int32_t Servo_ClampCommand(int32_t value);
int32_t Control_ComputeOutput(int32_t target, int32_t actual);
#endif
