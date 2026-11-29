from .base import traditional

def generate(case_id, seed, output_dir, config):
    return traditional(config, 'yarpgen', seed, output_dir)
