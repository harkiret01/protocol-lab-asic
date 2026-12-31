# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = pl_engine.v pl_receiver.v pl_fifo.v pl_store.v pl_ihp_sram.v pl_host.v project.v

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_sram/verilog/RM_IHPSG13_1P_256x32_c2_bm_bist.v
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_sram/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
# Both use only the chip's pins, so they also run on the finished layout.
COCOTB_TEST_MODULES = test,test_receiver_pins

# The default suite and the Receiver suite both run on the full hardware.
ifneq ($(GATES),yes)
ifeq ($(RECEIVER_TEST),yes)
SIM_BUILD = sim_build/rtl_receiver
TOPLEVEL = tb_receiver
VERILOG_SOURCES += $(PWD)/tb_receiver.v
COCOTB_TEST_MODULES = test_receiver
# RECEIVER_SRAM_TEST=yes swaps the register memory for the chip's real SRAM macro model.
ifeq ($(RECEIVER_SRAM_TEST),yes)
SIM_BUILD = sim_build/rtl_receiver_sram
COMPILE_ARGS += -DSIM -DFUNCTIONAL -DPL_USE_IHP_SRAM
SRAM_MODELS = $(PWD)/../build/pdk/sram
VERILOG_SOURCES += $(SRAM_MODELS)/RM_IHPSG13_1P_256x32_c2_bm_bist.v
VERILOG_SOURCES += $(SRAM_MODELS)/RM_IHPSG13_1P_core_behavioral_bm_bist.v
export RECEIVER_SRAM_TEST
endif
endif
endif

# The default run covers every original test. L1_COMPAT_TEST=yes additionally checks the
# L1 host contract with the symbol shifter compiled out.
ifeq ($(L1_COMPAT_TEST),yes)
SIM_BUILD = sim_build/rtl_l1_compat
COMPILE_ARGS += -DL1_COMPAT_TEST
COCOTB_TEST_FILTER ?= test_l1_fetch
endif

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
